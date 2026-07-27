from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppExceptionError
from app.features.note.models import Note
from app.features.user.models import SystemModule, User, UserModuleAccess, UserProfile, UserRole
from app.shared.constants import ModuleAccessStatus, ModuleCode, NoteVisibility, RoleName
from app.shared.security import hash_password
from tests.support.integration_database import AsyncSessionFactory

_DEFAULT_PASSWORD = "password123"


class TestFactoryError(AppExceptionError):
    """測試資料 factory 無法建立符合 domain invariant 的資料。"""

    status_code = 500
    code = "TEST_FACTORY_ERROR"
    message = "測試資料建立失敗"


@dataclass(frozen=True, slots=True)
class ApiUserCredentials:
    user_id: int
    username: str
    email: str
    password: str


def build_user(*, role_id: int, username: str, email: str, password: str) -> User:
    """建立尚未加入 Session 的 User。"""
    return User(
        user_uuid=uuid4(),
        username=username,
        email=email,
        password_hash=hash_password(password),
        is_active=True,
        role_id=role_id,
        permission_epoch=0,
    )


def build_user_module_access(
    *,
    user_id: int,
    module_id: int,
    status: ModuleAccessStatus = ModuleAccessStatus.ACTIVE,
) -> UserModuleAccess:
    """建立指定狀態的 Module access。"""
    return UserModuleAccess(
        user_id=user_id,
        module_id=module_id,
        status=status,
    )


def build_user_profile(*, user_id: int, nickname: str | None) -> UserProfile:
    """建立尚未加入 Session 的 UserProfile。"""
    return UserProfile(user_id=user_id, nickname=nickname)


def build_note(
    *,
    user_id: int,
    title: str,
    content: str,
    tags: list[str] | None,
    visibility: NoteVisibility,
    updated_at: datetime | None = None,
) -> Note:
    """建立尚未加入 Session 的 Note。"""
    note = Note(
        client_uuid=uuid4(),
        user_id=user_id,
        title=title,
        content=content,
        tags=tags,
        visibility=visibility.value,
    )
    if updated_at is not None:
        note.updated_at = updated_at
    return note


class ApiUserFactory:
    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        module_codes: frozenset[ModuleCode] = frozenset(),
        module_accesses: Mapping[ModuleCode, ModuleAccessStatus] | None = None,
        nickname: str | None = None,
    ) -> ApiUserCredentials:
        access_statuses = self._merge_module_accesses(module_codes, module_accesses)
        suffix = uuid4().hex[:12]
        username = f"api_user_{suffix}"
        email = f"{username}@example.com"
        async with self._session_factory() as session:
            role_id = await self._get_user_role_id(session)
            module_ids = await self._get_module_ids(session, access_statuses)
            user = build_user(
                role_id=role_id,
                username=username,
                email=email,
                password=_DEFAULT_PASSWORD,
            )
            session.add(user)
            await session.flush()
            related: list[object] = [
                build_user_module_access(
                    user_id=user.id,
                    module_id=module_ids[code],
                    status=access_statuses[code],
                )
                for code in sorted(access_statuses, key=lambda item: item.value)
            ]
            if nickname is not None:
                related.append(build_user_profile(user_id=user.id, nickname=nickname))
            session.add_all(related)
            await session.commit()
            return ApiUserCredentials(user.id, username, email, _DEFAULT_PASSWORD)

    @staticmethod
    async def _get_user_role_id(session: AsyncSession) -> int:
        role_id = await session.scalar(select(UserRole.id).where(UserRole.name == RoleName.USER))
        if role_id is None:
            raise TestFactoryError("lifespan baseline 缺少 User Role")
        return role_id

    @staticmethod
    async def _get_module_ids(
        session: AsyncSession,
        module_codes: Collection[ModuleCode],
    ) -> dict[ModuleCode, int]:
        if not module_codes:
            return {}
        modules = (await session.scalars(select(SystemModule).where(SystemModule.code.in_(module_codes)))).all()
        module_ids = {ModuleCode(module.code): module.id for module in modules}
        missing = set(module_codes).difference(module_ids)
        if missing:
            missing_codes = ", ".join(sorted(code.value for code in missing))
            raise TestFactoryError(f"lifespan baseline 缺少 Modules: {missing_codes}")
        return module_ids

    @staticmethod
    def _merge_module_accesses(
        module_codes: frozenset[ModuleCode],
        module_accesses: Mapping[ModuleCode, ModuleAccessStatus] | None,
    ) -> dict[ModuleCode, ModuleAccessStatus]:
        access_statuses = {code: ModuleAccessStatus.ACTIVE for code in module_codes}
        if module_accesses is None:
            return access_statuses
        duplicate_codes = module_codes.intersection(module_accesses)
        if duplicate_codes:
            duplicate_values = ", ".join(sorted(code.value for code in duplicate_codes))
            raise TestFactoryError(f"Module access 重複指定: {duplicate_values}")
        access_statuses.update(module_accesses)
        return access_statuses


class LegacyRoleFactory:
    """直接以 ORM 建立 v1 API 已不允許建立、但可能殘留於 DB 的歷史自訂角色，供 Admin Role 刪除規則測試。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create_unbound(self, *, name: str) -> int:
        async with self._session_factory() as session:
            role = UserRole(name=name, display_name=name, permissions=[], is_default=False)
            session.add(role)
            await session.commit()
            return role.id

    async def create_bound(self, *, name: str) -> int:
        async with self._session_factory() as session:
            role = UserRole(name=name, display_name=name, permissions=[], is_default=False)
            session.add(role)
            await session.flush()
            suffix = uuid4().hex[:12]
            user = build_user(
                role_id=role.id,
                username=f"legacy_{suffix}",
                email=f"legacy_{suffix}@example.com",
                password=_DEFAULT_PASSWORD,
            )
            session.add(user)
            await session.commit()
            return role.id


class NoteFactory:
    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        user_id: int,
        title: str,
        content: str,
        tags: list[str] | None,
        visibility: NoteVisibility,
        updated_at: datetime | None = None,
    ) -> int:
        async with self._session_factory() as session:
            note = build_note(
                user_id=user_id,
                title=title,
                content=content,
                tags=tags,
                visibility=visibility,
                updated_at=updated_at,
            )
            session.add(note)
            await session.flush()
            note_id = note.id
            await session.commit()
            return note_id
