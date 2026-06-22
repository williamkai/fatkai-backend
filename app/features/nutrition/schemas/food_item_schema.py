from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, computed_field, field_validator

from app.shared.base_schema import AutoSchema
from app.shared.constants import SearchScope


class _NutrientSanitizeMixin(AutoSchema):
    """核心營養素欄位的共用驗證邏輯 (null / 空字串 → 0.0)"""

    @field_validator("calories", "protein", "fat", "carbohydrates", mode="before", check_fields=False)
    @classmethod
    def sanitize_null_to_zero(cls, v: Any) -> Decimal | Any:
        if v is None or v == "":
            return Decimal("0")
        return v


class FoodSearchParams(AutoSchema):
    """[搜尋參數封裝] 食物資料庫搜尋"""

    keyword: str | None = Field(default=None, description="搜尋食物名稱與品牌")
    scope: SearchScope = Field(
        default=SearchScope.ALL,
        description=f"搜尋範圍策略 ({', '.join(s.value for s in SearchScope)})",
    )
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    sort_by: Literal["updated_at", "created_at", "calories", "protein", "fat", "carbohydrates"] = Field(
        default="updated_at", description="排序基準欄位"
    )
    order: Literal["asc", "desc"] = Field(default="desc", description="排序方向")


class FoodCreate(_NutrientSanitizeMixin):
    """[建立請求] 新增食物資料"""

    name: str = Field(..., min_length=1, max_length=100, description="食物名稱", examples=["大燕麥片"])
    brand: str | None = Field(None, max_length=50, description="品牌名稱", examples=["桂格"])
    description: str | None = Field(None, description="食物描述或備註")
    serving_amount: Decimal = Field(Decimal("1.000"), gt=0, description="每份數量", examples=[Decimal("100.000")])
    serving_unit: str = Field("g", max_length=20, description="單位", examples=["g"])
    total_servings: Decimal = Field(
        Decimal("1.000"), gt=0, description="包裝總份數 (參考用)", examples=[Decimal("1.000")]
    )
    calories: Decimal = Field(..., ge=0, description="熱量 (kcal)", examples=[Decimal("378.0")])
    protein: Decimal = Field(..., ge=0, description="蛋白質 (g)", examples=[Decimal("13.00")])
    fat: Decimal = Field(..., ge=0, description="脂肪總量 (g)", examples=[Decimal("8.00")])
    carbohydrates: Decimal = Field(..., ge=0, description="碳水總量 (g)", examples=[Decimal("67.00")])
    sodium: Decimal | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: Decimal | None = Field(None, ge=0, description="糖 (g)")
    fiber: Decimal | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: Decimal | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: Decimal | None = Field(None, ge=0, description="反式脂肪 (g)")


class FoodUpdate(_NutrientSanitizeMixin):
    """[更新請求] 修改食物資料 (全選填)"""

    name: str | None = Field(None, max_length=100, description="食物名稱")
    brand: str | None = Field(None, max_length=50, description="品牌名稱")
    description: str | None = Field(None, description="食物描述或備註")
    serving_amount: Decimal | None = Field(None, gt=0, description="每份數量")
    serving_unit: str | None = Field(None, max_length=20, description="單位")
    total_servings: Decimal | None = Field(None, gt=0, description="包裝總份數")
    calories: Decimal | None = Field(None, ge=0, description="熱量 (kcal)")
    protein: Decimal | None = Field(None, ge=0, description="蛋白質 (g)")
    fat: Decimal | None = Field(None, ge=0, description="脂肪總量 (g)")
    carbohydrates: Decimal | None = Field(None, ge=0, description="碳水總量 (g)")
    sodium: Decimal | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: Decimal | None = Field(None, ge=0, description="糖 (g)")
    fiber: Decimal | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: Decimal | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: Decimal | None = Field(None, ge=0, description="反式脂肪 (g)")


class FoodRead(AutoSchema):
    """[回傳格式] 食物資料與營養素"""

    id: int = Field(..., description="系統食物 ID")
    name: str = Field(..., description="食物名稱")
    brand: str | None = Field(None, description="品牌名稱")
    description: str | None = Field(None, description="食物描述或備註")
    serving_amount: Decimal = Field(..., description="每份數量")
    serving_unit: str = Field(..., description="單位")
    total_servings: Decimal = Field(..., description="本包裝含幾份")
    calories: Decimal = Field(..., description="熱量 (kcal)")
    protein: Decimal = Field(..., description="蛋白質 (g)")
    fat: Decimal = Field(..., description="脂肪總量 (g)")
    carbohydrates: Decimal = Field(..., description="碳水總量 (g)")
    saturated_fat: Decimal | None = Field(None, description="飽和脂肪 (g)")
    trans_fat: Decimal | None = Field(None, description="反式脂肪 (g)")
    sugar: Decimal | None = Field(None, description="糖 (g)")
    fiber: Decimal | None = Field(None, description="膳食纖維 (g)")
    sodium: Decimal | None = Field(None, description="鈉 (mg)")
    is_public: bool = Field(..., description="是否公開至全域食物庫")
    creator_id: int | None = Field(None, description="建立者 ID")
    parent_id: int | None = Field(None, description="來源食物 ID (Fork 而來)")

    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.brand} " if self.brand else ""
        return f"{brand_str}{self.name}"
