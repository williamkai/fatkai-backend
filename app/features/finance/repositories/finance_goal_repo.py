from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.finance.models import FinanceGoal
from app.features.finance.repositories._loaders import account_scalar_opts
from app.shared.base_repository import BaseRepository
from app.shared.constants import FinanceGoalStatus
from app.shared.types import PaginationResult


class FinanceGoalRepository(BaseRepository[FinanceGoal]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceGoal, db=db)

    async def list_by_user(
        self,
        user_id: int,
        status: str | None = None,
    ) -> Sequence[FinanceGoal]:
        """列出使用者的財務目標，可依狀態篩選。"""
        stmt = (
            select(FinanceGoal)
            .where(FinanceGoal.user_id == user_id, FinanceGoal.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        if status is not None:
            stmt = stmt.where(FinanceGoal.status == status)
        stmt = stmt.order_by(FinanceGoal.created_at.desc())
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def paginate_by_user(
        self,
        user_id: int,
        status: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> PaginationResult[FinanceGoal]:
        """分頁列出使用者的財務目標，可依狀態篩選。"""

        stmt = (
            select(FinanceGoal)
            .where(FinanceGoal.user_id == user_id, FinanceGoal.deleted_at.is_(None))
            .options(*self._read_opts())
        )
        if status is not None:
            stmt = stmt.where(FinanceGoal.status == status)
        stmt = stmt.order_by(FinanceGoal.created_at.desc(), FinanceGoal.id.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)  # type: ignore[return-value]

    async def get_by_user_and_id(self, user_id: int, goal_id: int) -> FinanceGoal | None:
        """取得使用者特定目標（IDOR 防護）。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.id == goal_id,
                FinanceGoal.user_id == user_id,
                FinanceGoal.deleted_at.is_(None),
            )
            .options(*self._read_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_id_for_update(self, user_id: int, goal_id: int) -> FinanceGoal | None:
        """取得owner-scoped active Goal row lock，等待後覆蓋identity map舊值。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.id == goal_id,
                FinanceGoal.user_id == user_id,
                FinanceGoal.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .with_for_update(of=FinanceGoal)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_active_linked_to_account(self, user_id: int, account_id: int) -> Sequence[FinanceGoal]:
        """取得連結到指定帳戶的所有進行中目標（交易寫入路徑用）。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.user_id == user_id,
                FinanceGoal.linked_account_id == account_id,
                FinanceGoal.status == FinanceGoalStatus.ACTIVE,
                FinanceGoal.deleted_at.is_(None),
            )
            .options(*self._scalar_opts())
        )
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def list_active_or_completed_linked_to_account_for_update(
        self,
        user_id: int,
        account_id: int,
    ) -> Sequence[FinanceGoal]:
        """鎖定指定Account的未封存Goal，供同步或軟刪write path使用。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.user_id == user_id,
                FinanceGoal.linked_account_id == account_id,
                FinanceGoal.status.in_([FinanceGoalStatus.ACTIVE, FinanceGoalStatus.COMPLETED]),
                FinanceGoal.deleted_at.is_(None),
            )
            .options(*self._scalar_opts())
            .with_for_update(of=FinanceGoal)
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def list_active_by_user(self, user_id: int) -> Sequence[FinanceGoal]:
        """Dashboard 用：取得進行中目標。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.user_id == user_id,
                FinanceGoal.status == FinanceGoalStatus.ACTIVE,
                FinanceGoal.deleted_at.is_(None),
            )
            .options(*self._read_opts())
            .order_by(FinanceGoal.target_date.asc().nulls_last(), FinanceGoal.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def exists_active_for_linked_account(
        self,
        user_id: int,
        linked_account_id: int,
        *,
        exclude_goal_id: int | None = None,
    ) -> bool:
        """指定帳戶是否已有其他進行中目標。"""
        stmt = select(FinanceGoal.id).where(
            FinanceGoal.user_id == user_id,
            FinanceGoal.linked_account_id == linked_account_id,
            FinanceGoal.status == FinanceGoalStatus.ACTIVE,
            FinanceGoal.deleted_at.is_(None),
        )
        if exclude_goal_id is not None:
            stmt = stmt.where(FinanceGoal.id != exclude_goal_id)
        result = await self.db.execute(stmt.limit(1))
        return result.scalar_one_or_none() is not None

    async def exists_non_archived_for_linked_account(
        self,
        user_id: int,
        linked_account_id: int,
        *,
        exclude_goal_id: int | None = None,
    ) -> bool:
        """指定帳戶是否已有其他未封存目標（active 或 completed）。"""
        stmt = select(FinanceGoal.id).where(
            FinanceGoal.user_id == user_id,
            FinanceGoal.linked_account_id == linked_account_id,
            FinanceGoal.status.in_([FinanceGoalStatus.ACTIVE, FinanceGoalStatus.COMPLETED]),
            FinanceGoal.deleted_at.is_(None),
        )
        if exclude_goal_id is not None:
            stmt = stmt.where(FinanceGoal.id != exclude_goal_id)
        result = await self.db.execute(stmt.limit(1))
        return result.scalar_one_or_none() is not None

    # ── 私有 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _read_opts() -> tuple:
        return (
            joinedload(FinanceGoal.linked_account).options(*account_scalar_opts()),
            noload(FinanceGoal.user),
        )

    @staticmethod
    def _scalar_opts() -> tuple:
        return (
            noload(FinanceGoal.user),
            noload(FinanceGoal.linked_account),
        )
