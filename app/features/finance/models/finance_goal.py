"""財務目標：current_amount 為快取進度，由帶 goal_id 的交易累加/回滾。

若設定 linked_account_id，進度改由綁定帳戶的 current_balance 決定（轉帳模式）；
API 不可直接 PATCH current_amount；達標時 Service 可能將 status 改為 completed。
"""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SyncUUIDMixin, TimestampMixin
from app.shared.constants import FinanceGoalStatus

if TYPE_CHECKING:
    from app.features.finance.models import FinanceAccount, FinanceTransaction
    from app.features.user.models import User


class FinanceGoal(Base, TimestampMixin, SyncUUIDMixin):
    __tablename__ = "finance_goals"
    __table_args__ = (
        Index("ix_finance_goal_user_status", "user_id", "status"),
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
        comment="目前進度快取（靠關聯交易累計，linked_account_id 設定時由帳戶餘額覆蓋）",
    )
    linked_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="綁定帳戶ID（設定後目標進度 = 帳戶餘額，適合專屬儲蓄/投資帳戶）",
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

    user: Mapped[User] = relationship("User", lazy="joined")
    linked_account: Mapped[FinanceAccount | None] = relationship(
        "FinanceAccount", foreign_keys=[linked_account_id], lazy="joined"
    )
    transactions: Mapped[list[FinanceTransaction]] = relationship(
        "FinanceTransaction", back_populates="goal", lazy="selectin"
    )
