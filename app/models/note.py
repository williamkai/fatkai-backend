from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .file_resource import FileResource
    from .user import User


class Note(Base, TimestampMixin):
    __tablename__ = "notes"
    __table_args__ = ({"comment": "個人筆記表"},)

    # =========================
    # 主鍵與擁有者
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID"
    )

    # =========================
    # 筆記內容
    # =========================
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="標題")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="內容")
    tags: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="標籤 (JSON或逗號分隔)")

    # =========================
    # Relationships
    # =========================
    user: Mapped[User] = relationship("User", lazy="joined")

    # 關聯圖片 (Polymorphic: 找出 resource_type='note' 且 resource_id=本筆記ID 的檔案)
    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==Note.id, FileResource.resource_type=='note')",
        viewonly=True,
        lazy="selectin",
        cascade="all, delete-orphan"
    )
