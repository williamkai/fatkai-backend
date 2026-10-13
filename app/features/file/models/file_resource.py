from __future__ import annotations

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin
from app.features.file.constants import ORIGINAL_FILENAME_MAX_LENGTH, PURPOSE_MAX_LENGTH
from app.shared.constants import FilePurpose


class FileResource(Base, TimestampMixin):
    __tablename__ = "file_resources"
    __table_args__ = (
        # 磁碟檔案生命週期以 url（檔名）對應：同一 url 只能有一列，刪除一列才不會連帶刪掉另一列仍引用的檔案；
        # 同時讓殘檔掃描的 WHERE url IN (...) 走索引
        Index("uq_file_resources_url", "url", unique=True),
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
    filename: Mapped[str | None] = mapped_column(
        String(ORIGINAL_FILENAME_MAX_LENGTH),
        nullable=True,
        comment="原始檔名",
    )
    file_type: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="MIME Type (image/jpeg...)")
    purpose: Mapped[str] = mapped_column(
        String(PURPOSE_MAX_LENGTH),
        nullable=False,
        default=FilePurpose.ATTACHMENT,
        server_default=FilePurpose.ATTACHMENT.value,
        index=True,
        comment="用途：attachment=各功能附件（未被引用即為孤兒）/ library=素材庫永久資產（不納入孤兒清除）",
    )
