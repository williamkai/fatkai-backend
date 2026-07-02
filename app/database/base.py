import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.utils.date_utils import now_utc


class SoftDeleteMixin:
    """
    軟刪除 Mixin：只用 deleted_at 作為刪除狀態。
    統一使用 deleted_at IS NULL / IS NOT NULL 判斷，不混用 is_deleted 布林欄位。
    """

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="刪除時間 (NULL 代表未刪除)",
    )

    def soft_delete(self) -> None:
        """執行軟刪除"""
        self.deleted_at = now_utc()

    @property
    def is_deleted(self) -> bool:
        """是否已被軟刪除（唯讀屬性，不寫入 DB）"""
        return self.deleted_at is not None


class TimestampMixin:
    """
    [通用 Mixin] 自動處理建立與更新時間
    內部統一使用 UTC，確保全球化與系統遷移的安全性。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        server_default=func.now(),
        nullable=False,
        comment="建立時間 (UTC)",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="最後更新時間 (UTC)",
    )


class Base(DeclarativeBase):
    """
    [ORM 基底] 所有 Model 都要繼承它。
    規範：所有繼承此類的子類別均須顯式定義 __tablename__。
    """

    id: Any  # 型別提示：讓 IDE 知道所有 Model 都有 id 欄位，不影響 DB schema


class SyncUUIDMixin:
    """
    [離線同步 Mixin] 供安卓 App 離線寫入使用。
    client_uuid 由 App 端在建立資料時生成，用於同步時的冪等識別。
    Migration 內部已處理 backfill（gen_random_uuid()），部署一次即完成。
    """

    client_uuid: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
        unique=True,
        index=True,
        comment="客戶端UUID (App離線生成，同步冪等鍵)",
    )
