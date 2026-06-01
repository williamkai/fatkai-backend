"""預算模板：與 FinanceBudgetItem 一對多，每項綁一 category 與 limit_amount。

本期起訖由 period_type + billing_start_day 計算（見 utils.period_calc），
執行狀況由 Service 事後加總 expense 交易，不寫回此表。
"""

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SyncUUIDMixin, TimestampMixin
from app.shared.constants import FinanceBudgetPeriodType

if TYPE_CHECKING:
    from app.features.finance.models import FinanceBudgetItem
    from app.features.user.models import User


class FinanceBudget(Base, TimestampMixin, SyncUUIDMixin):
    __tablename__ = "finance_budgets"
    __table_args__ = (
        CheckConstraint("billing_start_day BETWEEN 1 AND 31", name="ck_finance_budget_billing_start_day"),
        Index("ix_finance_budget_user_active", "user_id", "is_active"),
        {"comment": "記帳預算模板表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="預算名稱")
    period_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=FinanceBudgetPeriodType.MONTHLY.value,
        server_default=FinanceBudgetPeriodType.MONTHLY.value,
        comment=f"預算週期類型 ({'/'.join(t.value for t in FinanceBudgetPeriodType)})",
    )
    billing_start_day: Mapped[int] = mapped_column(
        Integer,
        default=1,
        server_default="1",
        nullable=False,
        comment="每期起算日（1~31，例如 2 代表每月 2 號起算）",
    )
    total_limit_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, comment="總預算上限")
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
        comment="是否啟用",
    )

    user: Mapped[User] = relationship("User", lazy="joined")
    items: Mapped[list[FinanceBudgetItem]] = relationship(
        "FinanceBudgetItem",
        back_populates="budget",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
