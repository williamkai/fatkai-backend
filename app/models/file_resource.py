from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    pass


class FileResource(Base, TimestampMixin):
    __tablename__ = "file_resources"
    __table_args__ = ({"comment": "統一檔案資源表 (圖片/文件)"},)

    # =========================
    # 主鍵與擁有者
    # =========================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, nullable=False, comment="主鍵ID")

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="上傳者ID"
    )

    # =========================
    # 檔案資訊
    # =========================
    url: Mapped[str] = mapped_column(String(500), nullable=False, comment="檔案連結 (S3/Local Path)")
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="原始檔名")
    file_type: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="MIME Type (如: image/jpeg)")

    # =========================
    # 多型關聯 (Polymorphic Association)
    # 用於連結不同實體 (Food, Exercise, Note)
    # =========================
    resource_type: Mapped[str] = mapped_column(String(50), index=True, nullable=False,
                                               comment="關聯類型 (如: food, note, exercise)")
    resource_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False, comment="關聯ID")
