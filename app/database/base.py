import re
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Boolean, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


# 1. 軟刪除模組 (Soft Delete)
class SoftDeleteMixin:
    is_deleted: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="0",
        comment="是否已刪除 (0:否, 1:是)"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="刪除時間"
    )

    def soft_delete(self):
        """執行軟刪除"""
        self.is_deleted = True
        self.deleted_at = datetime.now()

# 2. 時間戳模組
class TimestampMixin:
    """
    [通用 Mixin] 自動處理建立與更新時間
    內部統一使用 UTC，確保全球化與系統遷移的安全性。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        comment="建立時間"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="最後更新時間",
    )

# 3. ORM 基底
class Base(DeclarativeBase):
    """
    [ORM 基底] 所有 Model 都要繼承它

    💡 [Template Note]:
    1. 這個 Base 會自動將 ClassName 轉為 snake_case 的 table name。
       例如: UserLog -> user_log
    2. 若要自定義 Table 名稱，請在子類別定義: __tablename__ = "my_table"
    """

    id: Any
    __name__: str

    @declared_attr
    @classmethod
    def __tablename__(cls) -> str:
        # 自動將 ClassName 轉為 snake_case (例如 UserLog -> user_logs)
        name = cls.__name__
        # 簡單的正則轉換：大寫轉小寫並加底線
        name = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
        return name + "s"  # 自動加 s
