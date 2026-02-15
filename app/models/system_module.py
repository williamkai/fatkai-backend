from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user_module_access import UserModuleAccess


class SystemModule(Base, TimestampMixin):
    """
    系統模組表 (SystemModules)
    用途：定義系統有哪些「功能服務」可以讓使用者申請。
    例如：
    1. 飲食紀錄 (diet)
    2. 健身紀錄 (fitness)
    """
    __tablename__ = "system_modules"
    __table_args__ = ({"comment": "系統功能模組清單"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        index=True,
        comment="模組代碼 (用在程式判斷，如: diet, fitness)"
    )

    name: Mapped[str] = mapped_column(
        String(50),
        comment="模組名稱 (如: 飲食紀錄功能)"
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        comment="功能詳細描述"
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        comment="此功能是否目前開放申請 (False代表系統維護或下架)"
    )

    # 關聯
    access_records: Mapped[list[UserModuleAccess]] = relationship(back_populates="module")
