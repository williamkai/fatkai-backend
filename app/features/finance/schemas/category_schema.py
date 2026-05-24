from datetime import datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator

from app.shared.base_schema import AutoSchema
from app.shared.constants import FinanceCategoryType

CategoryTypeValue = Literal["income", "expense"]


class CategoryCreate(AutoSchema):
    """[建立請求] 新增自訂收支分類"""

    name: str = Field(..., min_length=1, max_length=100, description="分類名稱", examples=["外食"])
    category_type: CategoryTypeValue = Field(
        ...,
        description=f"分類類型 ({', '.join(t.value for t in FinanceCategoryType)})",
        examples=["expense"],
    )
    parent_id: int | None = Field(None, description="父層分類 ID（建立子分類時提供）")
    icon: str | None = Field(None, max_length=100, description="圖示（emoji 或圖示代碼）", examples=["🍜"])
    color: str | None = Field(None, max_length=30, description="顏色（Hex 或代碼）", examples=["#FF5733"])
    sort_order: int = Field(default=0, ge=0, description="排序權重（數字越小越前面）")
    client_uuid: str = Field(
        default_factory=lambda: str(uuid4()),
        description="客戶端唯一識別碼（Android 離線同步用；Web 端自動產生）",
    )

    @field_validator("category_type")
    @classmethod
    def validate_category_type(cls, v: str) -> str:
        valid = {t.value for t in FinanceCategoryType}
        if v not in valid:
            msg = f"category_type 必須為 {', '.join(sorted(valid))} 之一"
            raise ValueError(msg)
        return v


class CategoryUpdate(AutoSchema):
    """[更新請求] 修改自訂分類 (全選填；僅自訂分類可修改)"""

    name: str | None = Field(None, min_length=1, max_length=100, description="分類名稱")
    icon: str | None = Field(None, max_length=100, description="圖示")
    color: str | None = Field(None, max_length=30, description="顏色")
    sort_order: int | None = Field(None, ge=0, description="排序權重")


class CategoryBriefRead(AutoSchema):
    """[子組件] 交易 / 預算回傳時的分類摘要"""

    id: int = Field(..., description="分類 ID")
    name: str = Field(..., description="分類名稱")
    icon: str | None = Field(None, description="圖示")
    color: str | None = Field(None, description="顏色")


class CategoryRead(AutoSchema):
    """[回傳格式] 收支分類詳細資訊"""

    id: int = Field(..., description="分類 ID")
    name: str = Field(..., description="分類名稱")
    category_type: str = Field(..., description="分類類型 (income/expense)")
    icon: str | None = Field(None, description="圖示")
    color: str | None = Field(None, description="顏色")
    sort_order: int = Field(..., description="排序權重")
    is_system: bool = Field(..., description="是否為系統預設分類（系統分類不可修改/刪除）")
    parent_id: int | None = Field(None, description="父層分類 ID")
    parent: CategoryBriefRead | None = Field(None, description="父層分類摘要")
    children: list[CategoryBriefRead] = Field(default=[], description="子分類列表")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
