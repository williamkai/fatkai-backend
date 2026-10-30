"""預算明細列：一筆 budget 下對單一 category 的 limit_amount 上限。"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.finance.models import FinanceBudget, FinanceCategory


class FinanceBudgetItem(Base, TimestampMixin):
    __tablename__ = "finance_budget_items"
    __table_args__ = (
        CheckConstraint("limit_amount > 0", name="ck_finance_budget_item_limit_positive"),
        UniqueConstraint("budget_id", "category_id", name="uq_finance_budget_item_budget_category"),
        {"comment": "記帳分類預算明細表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    budget_id: Mapped[int] = mapped_column(
        ForeignKey("finance_budgets.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="預算ID",
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("finance_categories.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="分類ID",
    )
    limit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, comment="分類預算上限")

    budget: Mapped[FinanceBudget] = relationship(back_populates="items", lazy="raise")
    category: Mapped[FinanceCategory] = relationship(back_populates="budget_items", lazy="raise")
