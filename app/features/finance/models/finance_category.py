"""收支分類：user_id=NULL 為系統預設（bootstrap），否則為使用者自訂。

支援 parent/children 兩層；category_type 區分 income / expense。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import FinanceCategoryType

if TYPE_CHECKING:
    from app.features.finance.models import FinanceBudgetItem, FinanceTransaction
    from app.features.user.models import User


class FinanceCategory(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "finance_categories"
    __table_args__ = (
        Index(
            "uq_finance_category_system_root",
            "name",
            "category_type",
            unique=True,
            postgresql_where=text("user_id IS NULL AND parent_id IS NULL AND is_system IS TRUE AND deleted_at IS NULL"),
        ),
        Index(
            "uq_finance_category_user_root",
            "user_id",
            "name",
            "category_type",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL AND parent_id IS NULL AND deleted_at IS NULL"),
        ),
        Index(
            "uq_finance_category_user_child",
            "user_id",
            "parent_id",
            "name",
            "category_type",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL AND parent_id IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index("ix_finance_category_user_type", "user_id", "category_type"),
        {"comment": "記帳收支分類表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
        comment="使用者ID (NULL 代表系統預設分類)",
    )
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_categories.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="父層分類ID",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="分類名稱")
    category_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
        comment=f"分類類型 ({'/'.join(t.value for t in FinanceCategoryType)})",
    )
    icon: Mapped[str | None] = mapped_column(String(1000), nullable=True, comment="圖示")
    color: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="顏色")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False, comment="排序")
    is_system: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
        comment="是否為系統預設分類",
    )

    user: Mapped[User | None] = relationship(lazy="raise")
    parent: Mapped[FinanceCategory | None] = relationship(
        remote_side=[id],
        back_populates="children",
        lazy="raise",
    )
    children: Mapped[list[FinanceCategory]] = relationship(
        back_populates="parent",
        cascade="save-update, merge",
        lazy="raise",
    )
    transactions: Mapped[list[FinanceTransaction]] = relationship(back_populates="category", lazy="raise")
    budget_items: Mapped[list[FinanceBudgetItem]] = relationship(back_populates="category", lazy="raise")
