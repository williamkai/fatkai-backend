from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload

from app.features.finance.models import FinanceAccount, FinanceGoal
from app.shared.base_repository import BaseRepository
from app.shared.constants import FinanceGoalStatus
from app.shared.types import PaginationResult


def _goal_read_options() -> tuple:
    linked_account_load = joinedload(FinanceGoal.linked_account).options(
        noload(FinanceAccount.user),
        noload(FinanceAccount.transactions),
        noload(FinanceAccount.transfer_transactions),
        noload(FinanceAccount.credit_card_settings),
    )
    return (
        linked_account_load,
        noload(FinanceGoal.user),
        noload(FinanceGoal.transactions),
    )


def _goal_scalar_options() -> tuple:
    return (
        noload(FinanceGoal.user),
        noload(FinanceGoal.linked_account),
        noload(FinanceGoal.transactions),
    )


class FinanceGoalRepository(BaseRepository[FinanceGoal]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FinanceGoal, db=db)

    async def list_by_user(
        self,
        user_id: int,
        status: str | None = None,
    ) -> Sequence[FinanceGoal]:
        """列出使用者的財務目標，可依狀態篩選。"""
        stmt = select(FinanceGoal).where(FinanceGoal.user_id == user_id).options(*_goal_read_options())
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

        stmt = select(FinanceGoal).where(FinanceGoal.user_id == user_id).options(*_goal_read_options())
        if status is not None:
            stmt = stmt.where(FinanceGoal.status == status)
        stmt = stmt.order_by(FinanceGoal.created_at.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)  # type: ignore[return-value]

    async def get_by_user_and_id(self, user_id: int, goal_id: int) -> FinanceGoal | None:
        """取得使用者特定目標（IDOR 防護）。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.id == goal_id,
                FinanceGoal.user_id == user_id,
            )
            .options(*_goal_read_options())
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
            )
            .options(*_goal_scalar_options())
        )
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()

    async def list_active_or_completed_linked_to_account(self, user_id: int, account_id: int) -> Sequence[FinanceGoal]:
        """取得連結到指定帳戶的所有進行中或已完成目標（雙向 status 同步用）。"""
        stmt = (
            select(FinanceGoal)
            .where(
                FinanceGoal.user_id == user_id,
                FinanceGoal.linked_account_id == account_id,
                FinanceGoal.status.in_([FinanceGoalStatus.ACTIVE, FinanceGoalStatus.COMPLETED]),
            )
            .options(*_goal_scalar_options())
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
            )
            .options(*_goal_read_options())
            .order_by(FinanceGoal.target_date.asc().nulls_last(), FinanceGoal.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return result.scalars().unique().all()
