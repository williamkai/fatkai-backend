"""財務目標：必須綁定葉子帳戶；current_amount 為帳戶餘額快取。

進度由綁定帳戶 current_balance 決定；交易影響帳戶餘額後同步 status。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import FinanceGoalStatus

if TYPE_CHECKING:
    from app.features.finance.models import FinanceAccount
    from app.features.user.models import User


class FinanceGoal(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "finance_goals"
    __table_args__ = (
        CheckConstraint("target_amount > 0", name="ck_finance_goal_target_amount_positive"),
        Index("ix_finance_goal_user_status", "user_id", "status"),
        Index(
            "uq_finance_goal_non_archived_linked_account",
            "linked_account_id",
            unique=True,
            postgresql_where=text(
                "status IN ('active', 'completed') AND deleted_at IS NULL AND linked_account_id IS NOT NULL"
            ),
        ),
        {"comment": "財務目標表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="目標名稱")
    target_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, comment="目標金額")
    current_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        default=Decimal("0.00"),
        server_default="0",
        nullable=False,
        comment="目前進度快取（= 綁定葉子帳戶餘額）",
    )
    linked_account_id: Mapped[int] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="綁定葉子帳戶 ID（必填；目標進度 = 帳戶餘額）",
    )
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="目標日期")
    status: Mapped[str] = mapped_column(
        String(20),
        default=FinanceGoalStatus.ACTIVE.value,
        server_default=FinanceGoalStatus.ACTIVE.value,
        nullable=False,
        comment=f"目標狀態 ({'/'.join(s.value for s in FinanceGoalStatus)})",
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="備註")

    user: Mapped[User] = relationship(lazy="raise")
    linked_account: Mapped[FinanceAccount] = relationship(foreign_keys=[linked_account_id], lazy="raise")
