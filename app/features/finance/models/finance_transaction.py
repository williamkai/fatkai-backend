"""交易流水：記帳核心事實表。

amount 恆正；方向由 transaction_type 決定如何更新 Account.current_balance。
transfer 使用 account_id（來源）與 transfer_account_id（目標）。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import FinanceTransactionType

if TYPE_CHECKING:
    from app.features.finance.models import FinanceAccount, FinanceCategory
    from app.features.user.models import User


class FinanceTransaction(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "finance_transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_finance_transaction_amount_positive"),
        CheckConstraint(
            "(transaction_type = 'transfer') = (transfer_account_id IS NOT NULL)",
            name="ck_finance_transaction_transfer_account_id",
        ),
        CheckConstraint(
            "transfer_account_id IS NULL OR transfer_account_id <> account_id",
            name="ck_finance_transaction_transfer_distinct_account",
        ),
        Index("ix_finance_transaction_user_time", "user_id", "transaction_at"),
        Index("ix_finance_transaction_user_type", "user_id", "transaction_type"),
        Index("ix_finance_transaction_user_category", "user_id", "category_id"),
        # PWA /sync：WHERE user_id ORDER BY updated_at, id 的 keyset 游標查詢
        Index("ix_finance_transaction_user_updated", "user_id", "updated_at", "id"),
        {"comment": "記帳交易流水表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        comment="主要影響帳戶ID",
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_categories.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="收支分類ID",
    )
    transaction_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment=f"交易類型 ({'/'.join(t.value for t in FinanceTransactionType)})",
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, comment="交易金額，永遠存正數")
    transaction_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="交易時間",
    )
    merchant: Mapped[str | None] = mapped_column(String(300), nullable=True, comment="商家或交易對象")
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True, comment="交易描述")
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="備註")
    transfer_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
        comment="轉帳對方帳戶ID",
    )

    user: Mapped[User] = relationship(lazy="raise")
    account: Mapped[FinanceAccount] = relationship(
        back_populates="transactions",
        foreign_keys=[account_id],
        lazy="raise",
    )
    transfer_account: Mapped[FinanceAccount | None] = relationship(
        back_populates="transfer_transactions",
        foreign_keys=[transfer_account_id],
        lazy="raise",
    )
    category: Mapped[FinanceCategory | None] = relationship(
        back_populates="transactions",
        lazy="raise",
    )
