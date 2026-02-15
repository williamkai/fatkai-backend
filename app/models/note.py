from __future__ import annotations
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User
    from .file_resource import FileResource


class Note(Base, TimestampMixin):
    __tablename__ = "notes"
    __table_args__ = ({"comment": "筆記表"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)

    title: Mapped[str] = mapped_column(String(200), comment="標題")
    content: Mapped[str] = mapped_column(Text, comment="內容")
    tags: Mapped[str | None] = mapped_column(String(255), comment="標籤(JSON或逗號分隔)")

    user: Mapped["User"] = relationship("User")

    # 關聯圖片 (Polymorphic Association)
    # 這裡的 primaryjoin 意思是：找出 FileResource 裡 resource_type='note' 且 resource_id=本筆記ID 的檔案
    images: Mapped[list["FileResource"]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==Note.id, FileResource.resource_type=='note')",
        viewonly=True,
        lazy="selectin",
        cascade="all, delete-orphan"
    )