import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


# 1. 軟刪除模組 (Soft Delete)
class SoftDeleteMixin:
    """
    軟刪除 Mixin：只用 deleted_at 作為刪除狀態。
    統一使用 deleted_at IS NULL / IS NOT NULL 判斷，不混用 is_deleted 布林欄位。
    """

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,  # 加索引：幾乎所有查詢都需要過濾 deleted_at IS NULL
        comment="刪除時間 (NULL 代表未刪除)",
    )

    def soft_delete(self) -> None:
        """執行軟刪除"""
        self.deleted_at = datetime.now(UTC)  # 修正：加入時區

    @property
    def is_deleted(self) -> bool:
        """是否已被軟刪除（唯讀屬性，不寫入 DB）"""
        return self.deleted_at is not None


# 2. 時間戳模組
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


# 3. ORM 基底
class Base(DeclarativeBase):
    """
    [ORM 基底] 所有 Model 都要繼承它

    自動將 ClassName 轉為 snake_case 的 table name。
    例如: UserLog -> user_logs
    若要自定義 Table 名稱，請在子類別定義: __tablename__ = "my_table"
    """

    id: Any
    __name__: str

    @declared_attr
    @classmethod
    def __tablename__(cls) -> str:
        name = cls.__name__
        name = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
        return name + "s"
