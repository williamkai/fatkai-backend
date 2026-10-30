from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import desc, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload, selectinload

from app.core.exceptions import NotFoundError
from app.features.user.models import SystemModule, User, UserModuleAccess, UserProfile, UserRole
from app.features.user.repositories._loaders import user_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.constants import ModuleAccessStatus, ModuleCode, RoleName
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult


@dataclass(frozen=True, slots=True)
class RegistrationConflictState:
    email_exists: bool
    username_exists: bool


@dataclass(frozen=True, slots=True)
class PublicUserIdentity:
    user_uuid: UUID
    nickname: str | None


@dataclass(frozen=True, slots=True)
class ModuleEligibility:
    """另一方（非請求者）的 Module 資格投影：JWT 只代表請求者，接受邀請時須查資料庫。"""

    is_active: bool
    is_admin: bool
    has_module: bool

    @property
    def is_eligible(self) -> bool:
        return self.is_active and (self.is_admin or self.has_module)


class UserRepository(BaseRepository[User]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=User, db=db)

    async def get_registration_conflicts(
        self,
        *,
        email: str,
        username: str,
    ) -> RegistrationConflictState:
        stmt = select(
            exists().where(self.model.email == email.lower()).label("email_exists"),
            exists().where(func.lower(self.model.username) == username.lower()).label("username_exists"),
        )

        row = (await self.db.execute(stmt)).one()

        return RegistrationConflictState(
            email_exists=row.email_exists,
            username_exists=row.username_exists,
        )

    async def get_by_id(self, record_id: int) -> User | None:
        """覆寫：僅需 scalar 欄位時不預載任何 relationship。"""
        stmt = select(self.model).where(self.model.id == record_id).options(*user_scalar_opts())
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_uuid(self, record_uuid: str | UUID) -> User:
        """覆寫 BaseRepository 版本，補上完整序列化所需的 eager loading。"""
        stmt = select(self.model).options(*self._full_opts()).where(self.model.user_uuid == record_uuid)
        result = await self.db.execute(stmt)
        user = result.scalars().first()
        if user is None:
            raise NotFoundError(message="使用者不存在")
        return user

    async def get_existing_user_ids(self, user_ids: list[int]) -> list[int]:
        """過濾出 `user_ids` 中實際存在的 id（不存在的靜默略過，
        供批量授權模組使用——避免處理過程中某個 id 已被刪除就讓整批操作失敗）。"""
        stmt = select(User.id).where(User.id.in_(user_ids))
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_permission_epoch_by_id(self, user_id: int) -> int:
        """僅查 permission_epoch scalar，供 epoch 驗證 Cache-Aside miss 時使用。"""
        stmt = select(User.permission_epoch).where(User.id == user_id)
        result = await self.db.execute(stmt)
        epoch = result.scalar_one_or_none()
        if epoch is None:
            raise NotFoundError(message="使用者不存在")
        return epoch

    async def increment_permission_epoch(self, user_id: int) -> int:
        """遞增權限版本號；僅 flush，由 Service 負責 commit。"""
        stmt = (
            update(User)
            .where(User.id == user_id)
            .values(permission_epoch=User.permission_epoch + 1)
            .returning(User.permission_epoch)
        )
        result = await self.db.execute(stmt)
        return int(result.scalar_one())

    async def get_full_by_id(self, user_id: int) -> User:
        stmt = (
            select(self.model)
            .options(*self._full_opts())
            .where(self.model.id == user_id)
            .execution_options(populate_existing=True)
        )

        result = await self.db.execute(stmt)
        user = result.scalars().first()

        if user is None:
            raise NotFoundError(message="使用者不存在")

        return user

    async def get_with_module_access_by_id(self, user_id: int) -> User:
        stmt = select(self.model).options(*self._module_access_opts()).where(self.model.id == user_id)

        result = await self.db.execute(stmt)
        user = result.scalars().first()

        if not user:
            raise NotFoundError(message="使用者不存在")

        return user

    async def get_with_profile_by_id(self, user_id: int) -> User:
        stmt = select(self.model).options(*self._profile_only_opts()).where(self.model.id == user_id)

        result = await self.db.execute(stmt)
        user = result.scalars().first()

        if not user:
            raise NotFoundError(message="使用者不存在")

        return user

    async def map_nicknames_by_user_ids(self, user_ids: list[int]) -> dict[int, str | None]:
        """批次回傳 user_id → profile.nickname；無 profile／無暱稱則 value 為 None。"""
        if not user_ids:
            return {}
        unique_ids = list(dict.fromkeys(user_ids))
        stmt = select(UserProfile.user_id, UserProfile.nickname).where(UserProfile.user_id.in_(unique_ids))
        result = await self.db.execute(stmt)
        nickname_by_user_id = {user_id: nickname for user_id, nickname in result.all()}
        return {user_id: nickname_by_user_id.get(user_id) for user_id in unique_ids}

    async def map_public_identity_by_user_ids(self, user_ids: list[int]) -> dict[int, PublicUserIdentity]:
        """批次回傳 user_id → (user_uuid, profile.nickname)，一次 JOIN 查詢取得留言等場景所需的公開識別資訊。"""
        if not user_ids:
            return {}
        unique_ids = list(dict.fromkeys(user_ids))
        stmt = (
            select(User.id, User.user_uuid, UserProfile.nickname)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .where(User.id.in_(unique_ids))
        )
        result = await self.db.execute(stmt)
        return {
            user_id: PublicUserIdentity(user_uuid=user_uuid, nickname=nickname)
            for user_id, user_uuid, nickname in result.all()
        }

    async def get_module_eligibility(self, user_id: int, module_code: ModuleCode) -> ModuleEligibility | None:
        """單次查詢取得帳號啟用狀態、是否 admin、指定 Module 是否為 ACTIVE；使用者不存在回 None。"""
        has_module = exists().where(
            UserModuleAccess.user_id == User.id,
            UserModuleAccess.module_id == SystemModule.id,
            SystemModule.code == module_code.value,
            UserModuleAccess.status == ModuleAccessStatus.ACTIVE,
        )
        stmt = (
            select(User.is_active, UserRole.name, has_module)
            .join(UserRole, UserRole.id == User.role_id)
            .where(User.id == user_id)
        )
        row = (await self.db.execute(stmt)).first()
        if row is None:
            return None
        is_active, role_name, module_active = row
        return ModuleEligibility(
            is_active=is_active,
            is_admin=role_name == RoleName.ADMIN,
            has_module=bool(module_active),
        )

    async def is_admin_by_id(self, user_id: int) -> bool:
        """檢查指定使用者是否為 admin 角色；供跨 feature 授權判斷使用（例如聊天室踢人不可踢管理員）。"""
        stmt = select(UserRole.name).join(User, User.role_id == UserRole.id).where(User.id == user_id)
        role_name = (await self.db.execute(stmt)).scalar()
        return role_name == RoleName.ADMIN

    async def list_admin_user_ids(self) -> list[int]:
        """回傳所有 admin 角色且啟用中的使用者 id；供跨 feature 的「站方內容」查詢限定作者（例如公開導覽文章）。"""
        stmt = (
            select(User.id)
            .join(UserRole, User.role_id == UserRole.id)
            .where(UserRole.name == RoleName.ADMIN.value, User.is_active.is_(True))
            .order_by(User.id)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(self.model).options(*user_scalar_opts()).where(self.model.email == email.lower())
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_username(self, username: str) -> User | None:
        stmt = select(self.model).options(*self._full_opts()).where(func.lower(self.model.username) == username.lower())
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_all_users(
        self, page: int, per_page: int, keyword: str | None, is_active: bool | None, role_id: int | None = None
    ) -> PaginationResult[User]:
        """
        [Admin] 取得所有使用者列表 (含分頁與所有關聯資料預加載)
        """
        stmt = select(self.model).options(*self._full_opts()).order_by(desc(self.model.created_at))
        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            stmt = stmt.where(
                or_(
                    self.model.username.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.email.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.profile.has(UserProfile.nickname.ilike(pattern, escape=LIKE_ESCAPE_CHAR)),
                )
            )
        if is_active is not None:
            stmt = stmt.where(self.model.is_active == is_active)
        if role_id is not None:
            stmt = stmt.where(self.model.role_id == role_id)
        return await self._paginate(stmt, page, per_page)

    async def update(self, record_id: int, obj_in: dict[str, Any]) -> User | None:
        """覆寫：更新後 re-fetch 完整 graph，供 UserReadAdmin 序列化。"""
        if not obj_in:
            try:
                return await self.get_full_by_id(record_id)
            except NotFoundError:
                return None
        stmt = (
            update(self.model)
            .where(self.model.id == record_id)
            .values(**obj_in)
            .execution_options(synchronize_session="fetch")
        )
        await self.db.execute(stmt)
        await self._save_to_db()
        try:
            return await self.get_full_by_id(record_id)
        except NotFoundError:
            return None

    async def lock_or_create_profile(self, user_id: int) -> UserProfile:
        """
        以 FOR UPDATE 鎖定並重讀 Profile；缺少時以 ON CONFLICT DO NOTHING 建立後再鎖定。
        讓 Profile read-modify-write 序列化，並避免併發首次建立撞 unique。
        """
        profile = await self._select_profile_for_update(user_id)
        if profile is not None:
            return profile

        stmt = (
            insert(UserProfile)
            .from_select(["user_id"], select(self.model.id).where(self.model.id == user_id))
            .on_conflict_do_nothing(index_elements=[UserProfile.user_id])
        )
        await self.db.execute(stmt)

        profile = await self._select_profile_for_update(user_id)
        if profile is None:
            raise NotFoundError(message="使用者不存在")
        return profile

    async def update_profile(self, profile: UserProfile, profile_data: dict[str, Any]) -> User:
        """更新已由 lock_or_create_profile 鎖定的 Profile，flush 後回傳完整 User graph。"""
        for key, value in profile_data.items():
            setattr(profile, key, value)
        await self._save_to_db(instances=profile)
        return await self.get_full_by_id(profile.user_id)

    async def _select_profile_for_update(self, user_id: int) -> UserProfile | None:
        stmt = (
            select(UserProfile)
            .where(UserProfile.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    @staticmethod
    def _full_opts() -> LoaderOptions:
        """載入 role + profile + module_access（含 module）。"""
        return (
            joinedload(User.role),
            joinedload(User.profile),
            selectinload(User.module_access).joinedload(UserModuleAccess.module),
            noload(User.social_accounts),
        )

    @staticmethod
    def _profile_only_opts() -> LoaderOptions:
        """只載入 profile。"""
        return (
            noload(User.role),
            joinedload(User.profile),
            noload(User.module_access),
            noload(User.social_accounts),
        )

    @staticmethod
    def _module_access_opts() -> LoaderOptions:
        """只載入 module_access（含 module）。"""
        return (
            noload(User.role),
            noload(User.profile),
            selectinload(User.module_access).joinedload(UserModuleAccess.module),
            noload(User.social_accounts),
        )
