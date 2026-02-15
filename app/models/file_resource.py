from __future__ import annotations
from typing import TYPE_CHECKING

from sqlalchemy import String, Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .note import Note


class FileResource(Base, TimestampMixin):
    __tablename__ = "file_resources"
    __table_args__ = ({"comment": "統一檔案資源表"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)

    url: Mapped[str] = mapped_column(String(500), nullable=False, comment="檔案連結")
    filename: Mapped[str] = mapped_column(String(255), comment="原始檔名")
    file_type: Mapped[str] = mapped_column(String(50), comment="MIME Type")

    # --- 關鍵：只留這兩欄，不寫 relationship ---
    resource_type: Mapped[str] = mapped_column(String(50), index=True, comment="關聯類型")
    resource_id: Mapped[int] = mapped_column(Integer, index=True, comment="關聯ID")