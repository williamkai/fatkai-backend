from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.user.models import User


class Exercise(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "exercises"
    __table_args__ = (
        Index(
            "uq_exercise_fork_active",
            "creator_id",
            "parent_id",
            unique=True,
            postgresql_where=text("parent_id IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index(
            "uq_exercise_public_root_active",
            text("lower(name)"),
            text("lower(COALESCE(part, ''))"),
            unique=True,
            postgresql_where=text("parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL"),
        ),
        Index("ix_exercise_public_name", "is_public", "name"),
        Index("ix_exercise_creator", "creator_id", "is_public"),
        {"comment": "健身動作資料表 (支援軟刪除與自訂動作衍生)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("exercises.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
        comment="父動作ID (來源/衍生關係)",
    )
    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="動作名稱")
    part: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True, comment="訓練部位")
    exercise_type: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="動作類型 (槓鈴/啞鈴/機械...)")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="動作說明或備註")
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否公開")
    creator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="建立者ID",
    )
    last_editor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="最後編輯者ID",
    )
    image_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("file_resources.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="代表圖片檔案ID",
    )

    parent: Mapped[Exercise | None] = relationship(remote_side=[id], back_populates="children", lazy="raise")
    children: Mapped[list[Exercise]] = relationship(back_populates="parent", cascade="save-update, merge", lazy="raise")
    creator: Mapped[User | None] = relationship(foreign_keys=[creator_id], lazy="raise")
    last_editor: Mapped[User | None] = relationship(foreign_keys=[last_editor_id], lazy="raise")
    image_file: Mapped[FileResource | None] = relationship(foreign_keys=[image_file_id], lazy="raise")

    @property
    def image_url(self) -> str | None:
        """回傳已載入代表圖片的公開網址。"""
        if self.image_file_id is None:
            return None
        return self.image_file.url if self.image_file else None
