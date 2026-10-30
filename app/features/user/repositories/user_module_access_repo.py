from collections.abc import Sequence
from typing import cast

from sqlalchemy import desc, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload

from app.features.user.models import SystemModule, User, UserModuleAccess
from app.features.user.repositories._loaders import user_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.constants import ModuleAccessStatus
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult


class UserModuleAccessRepository(BaseRepository[UserModuleAccess]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=UserModuleAccess, db=db)

    async def create_many(self, data_list: Sequence[dict[str, object]]) -> None:
        """批次建立多筆存取紀錄；單次flush，不逐筆refresh（回傳值不會被使用時採用）。"""
        if not data_list:
            return
        instances = [self.model(**data) for data in data_list]
        self.db.add_all(instances)
        await self._save_to_db()

    async def get_records_by_user_id(self, user_id: int) -> Sequence[UserModuleAccess]:
        stmt = select(self.model).where(self.model.user_id == user_id)
        stmt = stmt.options(*self._for_read_opts())
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def get_record(self, user_id: int, module_id: int, *, for_update: bool = False) -> UserModuleAccess | None:
        stmt = select(self.model).where(self.model.user_id == user_id, self.model.module_id == module_id)
        stmt = stmt.options(*self._for_read_opts())
        if for_update:
            # 只鎖授權列，並重載既有 identity，確保轉態判斷使用鎖定後的最新狀態。
            stmt = stmt.with_for_update(of=self.model).execution_options(populate_existing=True)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def reapply_if_status_unchanged(
        self,
        user_id: int,
        module_id: int,
        expected_status: ModuleAccessStatus,
    ) -> bool:
        """僅在申請狀態未被其他交易改動時重新送審。"""
        stmt = (
            update(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.module_id == module_id,
                self.model.status == expected_status.value,
            )
            .values(status=ModuleAccessStatus.PENDING.value, admin_note=None)
            .execution_options(synchronize_session=False)
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount == 1

    async def set_status_if_changed(
        self,
        user_id: int,
        module_id: int,
        status: ModuleAccessStatus,
        *,
        admin_note: str | None = None,
        clear_admin_note: bool = False,
    ) -> bool:
        """
        條件式轉態：只在目前狀態不是 status 時更新，回傳是否真的改到 row。
        clear_admin_note=True 時一併清空舊備註（例如 REVOKED 重新授權不應殘留「手動撤銷」）。
        Read Committed 下並行 UPDATE 會在等待後重新評估 WHERE，故同一轉態只有一個請求回 True。
        """
        values: dict[str, object] = {"status": status.value}
        if admin_note is not None:
            values["admin_note"] = admin_note
        elif clear_admin_note:
            values["admin_note"] = None
        stmt = (
            update(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.module_id == module_id,
                self.model.status != status.value,
            )
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        result = cast(CursorResult, await self.db.execute(stmt))
        await self._save_to_db()
        return result.rowcount == 1

    async def search_access_records(
        self,
        keyword: str | None = None,
        module_code: str | None = None,
        status: str | None = None,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[UserModuleAccess]:
        """
        後台專用的多功能搜尋。
        有過濾條件時用 contains_eager（搭配顯式 join），
        無過濾條件時用 joinedload，避免雙重 JOIN。
        """
        stmt = select(self.model)

        if module_code:
            stmt = stmt.join(UserModuleAccess.module)
            stmt = stmt.options(contains_eager(UserModuleAccess.module))
            stmt = stmt.where(SystemModule.code == module_code)
        else:
            stmt = stmt.options(joinedload(UserModuleAccess.module))

        if status:
            stmt = stmt.where(self.model.status == status)

        if keyword:
            stmt = stmt.join(UserModuleAccess.user)
            stmt = stmt.options(contains_eager(UserModuleAccess.user).options(*user_scalar_opts()))
            pattern = f"%{escape_like(keyword)}%"
            stmt = stmt.where(
                User.email.ilike(pattern, escape=LIKE_ESCAPE_CHAR)
                | User.username.ilike(pattern, escape=LIKE_ESCAPE_CHAR)
            )
        else:
            stmt = stmt.options(joinedload(UserModuleAccess.user).options(*user_scalar_opts()))

        stmt = stmt.order_by(
            desc(self.model.status == ModuleAccessStatus.PENDING),
            desc(self.model.updated_at),
        )
        return await self._paginate(stmt, page, per_page)

    @staticmethod
    def _for_read_opts() -> LoaderOptions:
        return (
            joinedload(UserModuleAccess.user).options(*user_scalar_opts()),
            joinedload(UserModuleAccess.module),
        )
