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

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="標題")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="內容")

    # 修正：由 String(255) 改為 Text
    # 標籤若是 JSON 格式（如 ["健身","減脂"]），字串長度不固定
    # Text 不限長度，不會因標籤數量多而截斷
    tags: Mapped[str | None] = mapped_column(Text, nullable=True, comment='標籤 (JSON 陣列格式，如 ["健身","飲食"])')

    user: Mapped[User] = relationship("User", lazy="joined")

    # viewonly=True 不能有 cascade 寫入操作，移除 cascade="all, delete-orphan"
    # 圖片刪除透過 FileResource 本身的 FK 或 NoteService 處理
    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==Note.id, FileResource.resource_type=='note')",
        viewonly=True,
        lazy="selectin",
    )
