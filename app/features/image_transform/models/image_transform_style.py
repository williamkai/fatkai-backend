from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin


class ImageTransformStyle(Base, TimestampMixin, SoftDeleteMixin):
    """圖片轉換風格：由管理員在後台建立，保存一組生成參數（見 ADR-0009）。"""

    __tablename__ = "image_transform_styles"
    __table_args__ = (
        # 軟刪除後可重新使用同一個 code
        Index(
            "uq_image_transform_styles_code_active",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        {"comment": "圖片轉換風格表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    code: Mapped[str] = mapped_column(String(30), nullable=False, comment="風格代碼（建立後不可修改）")
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="顯示名稱")
    description: Mapped[str] = mapped_column(
        String(200), nullable=False, default="", server_default="", comment="風格說明"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true"), comment="是否開放一般使用者選用"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="排序（小到大）"
    )
    params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, comment="生成參數 (GenerationParams JSON；seed 為 null 代表每次隨機)"
    )
