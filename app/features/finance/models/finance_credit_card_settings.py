"""信用卡帳戶附屬設定（1:1 FinanceAccount）。

結帳日/繳款日等供 UI；目前後端不據此自動拆帳或調整交易。
"""

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.finance.models import FinanceAccount


class FinanceCreditCardSettings(Base, TimestampMixin):
    __tablename__ = "finance_credit_card_settings"
    __table_args__ = (
        CheckConstraint("billing_day BETWEEN 1 AND 31", name="ck_finance_credit_card_billing_day"),
        CheckConstraint("payment_due_day BETWEEN 1 AND 31", name="ck_finance_credit_card_payment_due_day"),
        {"comment": "信用卡帳戶設定表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    account_id: Mapped[int] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        comment="信用卡帳戶ID",
    )
    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, comment="信用額度")
    billing_day: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="每月結帳日")
    payment_due_day: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="每月繳款截止日")
    default_payment_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="預設繳款帳戶ID",
    )

    account: Mapped[FinanceAccount] = relationship(
        "FinanceAccount",
        back_populates="credit_card_settings",
        foreign_keys=[account_id],
        lazy="joined",
    )
    default_payment_account: Mapped[FinanceAccount | None] = relationship(
        "FinanceAccount",
        foreign_keys=[default_payment_account_id],
        lazy="joined",
    )
