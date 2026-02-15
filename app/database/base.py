import re
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


class TimestampMixin:
    """
    [通用 Mixin] 自動處理建立與更新時間
    內部統一使用 UTC，確保全球化與系統遷移的安全性。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, comment="建立時間 (UTC)"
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
        # 取得類別名稱，例如 "UserORM" 或 "DietLog"
        name = cls.__name__

        # 1. 移除 ORM 後綴 (如果有的話)，讓表名回歸業務名稱
        if name.endswith("ORM"):
            name = name[:-3]

        # 2. 將大寫字母前加上底線並轉小寫 (CamelCase to snake_case)
        # 例如 DietLog -> diet_log
        return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
