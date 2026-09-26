from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.features.image_transform.constants import ERROR_MESSAGE_MAX_LENGTH
from app.shared.constants import ImageTransformStatus

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.image_transform.models.image_transform_style import ImageTransformStyle
    from app.features.user.models import User


class ImageTransformJob(Base, TimestampMixin):
    """圖片轉換 Job：原圖與結果圖皆為 FileResource，由背景 worker 非同步處理。"""

    __tablename__ = "image_transform_jobs"
    __table_args__ = (
        Index("ix_image_transform_jobs_user_id_status", "user_id", "status"),
        {"comment": "圖片轉換 Job 表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="建立者ID",
    )
    source_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("file_resources.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="原圖檔案資源ID（檔案被 Admin 刪除時為 NULL）",
    )
    result_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("file_resources.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="結果圖檔案資源ID（尚未完成、失敗或檔案被刪除時為 NULL）",
    )
    style_id: Mapped[int | None] = mapped_column(
        ForeignKey("image_transform_styles.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="轉換風格ID（試跑為 NULL；風格為軟刪除，一般不會變成 NULL）",
    )
    is_trial: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        comment="是否為管理員試跑（不屬於任何風格）",
    )
    params: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="建立時決定的完整生成參數快照（含實際 seed）；v2 之前的舊資料為 NULL",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=ImageTransformStatus.PENDING.value,
        server_default=ImageTransformStatus.PENDING.value,
        nullable=False,
        comment=f"Job 狀態 ({'/'.join(s.value for s in ImageTransformStatus)})",
    )
    error_message: Mapped[str | None] = mapped_column(
        String(ERROR_MESSAGE_MAX_LENGTH),
        nullable=True,
        comment="失敗原因（僅 failed 時有值）",
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="worker 開始處理時間 (UTC)；尚未開始為 NULL，處理逾時由此起算",
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="完成時間 (UTC)；成功或失敗時寫入",
    )

    user: Mapped[User] = relationship(lazy="raise")
    style: Mapped[ImageTransformStyle | None] = relationship(lazy="raise")
    source_file: Mapped[FileResource | None] = relationship(foreign_keys=[source_file_id], lazy="raise")
    result_file: Mapped[FileResource | None] = relationship(foreign_keys=[result_file_id], lazy="raise")
