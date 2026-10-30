"""帳戶實體：錢包／銀行／信用卡等。

current_balance 為快取，隨交易 CRUD 更新，非從流水重算。
account_nature 用於 Dashboard 淨資產（asset 加、liability 減）。
credit_card_settings 為 1:1 選用子表。
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import FinanceAccountNature, FinanceAccountType

if TYPE_CHECKING:
    from app.features.finance.models import FinanceCreditCardSettings, FinanceTransaction
    from app.features.user.models import User


class FinanceAccount(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "finance_accounts"
    __table_args__ = (
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_finance_account_parent_not_self"),
        Index(
            "uq_finance_account_user_name_active",
            "user_id",
            "name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_finance_account_user_type", "user_id", "account_type"),
        Index("ix_finance_account_user_deleted", "user_id", "deleted_at"),
        {"comment": "記帳帳戶表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="帳戶名稱")
    account_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        index=True,
        comment=f"帳戶類型 ({'/'.join(t.value for t in FinanceAccountType)})",
    )
    account_nature: Mapped[str] = mapped_column(
        String(20),
        default=FinanceAccountNature.ASSET.value,
        server_default=FinanceAccountNature.ASSET.value,
        nullable=False,
        comment=f"帳戶性質 ({'/'.join(n.value for n in FinanceAccountNature)})",
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        default="TWD",
        server_default="TWD",
        nullable=False,
        comment="幣別",
    )
    initial_balance: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        default=Decimal("0.00"),
        server_default="0",
        nullable=False,
        comment="初始餘額",
    )
    current_balance: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        default=Decimal("0.00"),
        server_default="0",
        nullable=False,
        comment="目前餘額快取",
    )

    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="備註")
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_accounts.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="父層帳戶 ID（容器總覽）",
    )

    user: Mapped[User] = relationship(lazy="raise")
    parent: Mapped[FinanceAccount | None] = relationship(
        remote_side=[id],
        back_populates="children",
        foreign_keys=[parent_id],
        lazy="raise",
    )
    children: Mapped[list[FinanceAccount]] = relationship(
        back_populates="parent",
        foreign_keys=[parent_id],
        lazy="raise",
    )
    credit_card_settings: Mapped[FinanceCreditCardSettings | None] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        foreign_keys="FinanceCreditCardSettings.account_id",
        lazy="raise",
    )
    transactions: Mapped[list[FinanceTransaction]] = relationship(
        back_populates="account",
        foreign_keys="FinanceTransaction.account_id",
        lazy="raise",
    )
    transfer_transactions: Mapped[list[FinanceTransaction]] = relationship(
        back_populates="transfer_account",
        foreign_keys="FinanceTransaction.transfer_account_id",
        lazy="raise",
    )
