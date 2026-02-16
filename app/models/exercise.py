from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin

if TYPE_CHECKING:
    from .file_resource import FileResource
    from .user import User


class Exercise(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "exercises"
    __table_args__ = (
        UniqueConstraint(
            "name", "part", "parent_id", "exercise_type", "creator_id", "deleted_at",
            name="uq_exercise_uid"
        ),
        {"comment": "健身動作資料表 (支援軟刪除與自訂動作衍生)"},
    )

    # =========================
    # 主鍵與識別
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("exercises.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="父動作ID (來源/衍生關係)"
    )

    # =========================
    # 動作資訊
    # =========================
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="動作名稱")
    part: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True, comment="訓練部位 (如: 胸, 腿, 背)")
    exercise_type: Mapped[str | None] = mapped_column(String(50), nullable=True,
                                                      comment="動作類型 (如: 槓鈴、啞鈴、機械)")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="動作說明或備註")

    # =========================
    # 權限與管理
    # =========================
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False,
                                            comment="是否公開 (系統預設或公開庫)")

    creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="建立者ID (使用者刪除時設為NULL)"
    )
    last_editor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        comment="最後編輯者ID"
    )

    # =========================
    # Relationships
    # =========================
    # 自關聯
    parent: Mapped["Exercise"] = relationship("Exercise", remote_side=[id], backref="children", lazy="selectin")

    # 使用者關聯
    creator: Mapped[User] = relationship("User", foreign_keys=[creator_id], lazy="joined")
    last_editor: Mapped[User] = relationship("User", foreign_keys=[last_editor_id], lazy="joined")

    # 圖片資源 (唯讀)
    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==Exercise.id, FileResource.resource_type=='exercise')",
        viewonly=True,
        lazy="selectin"
    )