from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.features.restaurant.schemas._decimal_types import MenuCaloriesDecimal, MenuMacroDecimal, MenuSodiumDecimal
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.numeric import ApiDecimal
from app.shared.schema_validators import reject_explicit_null_fields

_NAME_MAX_LENGTH = 50
_DESCRIPTION_MAX_LENGTH = 500
# 整數元；上限只在 API 檢查（issue #16）
_PRICE_MIN = 1
_PRICE_MAX = 9999


class AdminMenuItemListParams(AutoSchema):
    """[Admin 查詢參數] Menu Item 列表；已刪除的不列出。"""

    keyword: str | None = Field(
        default=None, max_length=_NAME_MAX_LENGTH, description="名稱包含此字串（不分大小寫）；空字串視同未帶"
    )
    is_active: bool | None = Field(default=None, description="啟用狀態；未提供時查詢全部")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    sort_by: Literal["updated_at", "name", "price"] = Field(default="updated_at", description="排序基準欄位")
    order: Literal["asc", "desc"] = Field(default="desc", description="排序方向；同值時依 id 同方向排序")


class MenuItemCreate(AutoSchema):
    """[Admin 建立請求] 新增 Menu Item；營養素皆為每份數值。"""

    name: str = Field(
        ..., min_length=1, max_length=_NAME_MAX_LENGTH, description="菜色名稱；不分大小寫不可與未刪除者重複"
    )
    description: str | None = Field(default=None, max_length=_DESCRIPTION_MAX_LENGTH, description="菜色說明")
    price: int = Field(..., ge=_PRICE_MIN, le=_PRICE_MAX, description="每份價格 (整數元)", examples=[120])
    calories: MenuCaloriesDecimal = Field(..., description="每份熱量 (kcal，1 位小數，超過時四捨五入)")
    protein: MenuMacroDecimal = Field(..., description="每份蛋白質 (g，2 位小數，超過時四捨五入)")
    fat: MenuMacroDecimal = Field(..., description="每份脂肪 (g，2 位小數，超過時四捨五入)")
    carbohydrates: MenuMacroDecimal = Field(..., description="每份碳水 (g，2 位小數，超過時四捨五入)")
    sodium: MenuSodiumDecimal = Field(..., description="每份鈉 (mg，整數，超過時四捨五入)")
    is_active: bool = Field(default=True, description="是否啟用；停用後不可再加入訂購餐次，已加入者不受影響")


class MenuItemUpdate(AutoSchema):
    """[Admin 更新請求] 部分修改 Menu Item；只有 description 可設為 null（清空）。"""

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=_NAME_MAX_LENGTH,
        description="菜色名稱；不分大小寫不可與未刪除者重複",
        json_schema_extra=omit_null_in_json_schema,
    )
    description: str | None = Field(
        default=None, max_length=_DESCRIPTION_MAX_LENGTH, description="菜色說明；null 表示清空"
    )
    price: int | None = Field(
        default=None,
        ge=_PRICE_MIN,
        le=_PRICE_MAX,
        description="每份價格 (整數元)",
        json_schema_extra=omit_null_in_json_schema,
    )
    calories: MenuCaloriesDecimal | None = Field(
        default=None, description="每份熱量 (kcal)", json_schema_extra=omit_null_in_json_schema
    )
    protein: MenuMacroDecimal | None = Field(
        default=None, description="每份蛋白質 (g)", json_schema_extra=omit_null_in_json_schema
    )
    fat: MenuMacroDecimal | None = Field(
        default=None, description="每份脂肪 (g)", json_schema_extra=omit_null_in_json_schema
    )
    carbohydrates: MenuMacroDecimal | None = Field(
        default=None, description="每份碳水 (g)", json_schema_extra=omit_null_in_json_schema
    )
    sodium: MenuSodiumDecimal | None = Field(
        default=None, description="每份鈉 (mg)", json_schema_extra=omit_null_in_json_schema
    )
    is_active: bool | None = Field(
        default=None,
        description="是否啟用；停用後不可再加入訂購餐次，已加入者不受影響",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> MenuItemUpdate:
        reject_explicit_null_fields(
            self, ("name", "price", "calories", "protein", "fat", "carbohydrates", "sodium", "is_active")
        )
        return self


class MenuItemRead(AutoSchema):
    """[回傳格式] Menu Item（後臺）"""

    id: int = Field(..., description="Menu Item ID")
    name: str = Field(..., description="菜色名稱")
    description: str | None = Field(..., description="菜色說明")
    price: int = Field(..., description="每份價格 (整數元)")
    calories: ApiDecimal = Field(..., description="每份熱量 (kcal)")
    protein: ApiDecimal = Field(..., description="每份蛋白質 (g)")
    fat: ApiDecimal = Field(..., description="每份脂肪 (g)")
    carbohydrates: ApiDecimal = Field(..., description="每份碳水 (g)")
    sodium: ApiDecimal = Field(..., description="每份鈉 (mg)")
    is_active: bool = Field(..., description="是否啟用")
    image_url: str | None = Field(..., description="代表圖片公開網址 (相對路徑)；沒有圖片時為 null")
    created_at: datetime = Field(..., description="建立時間 (UTC)")
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)")
