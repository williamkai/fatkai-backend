from __future__ import annotations

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin
from app.shared.constants import ResourceType


class FileResource(Base, TimestampMixin):
    __tablename__ = "file_resources"
    __table_args__ = (
        Index("ix_file_resource_type_id", "resource_type", "resource_id"),
        {"comment": "統一檔案資源表 (圖片/文件；使用關聯由各資源表或附件表維護)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="上傳者ID",
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False, comment="檔案連結 (S3/Local Path)")
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="原始檔名")
    file_type: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="MIME Type (image/jpeg...)")
    resource_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment=f"[Deprecated] 舊版多型關聯類型 ({'/'.join(r.value for r in ResourceType)})",
    )
    resource_id: Mapped[int] = mapped_column(Integer, nullable=False, comment="[Deprecated] 舊版多型關聯資源ID")
