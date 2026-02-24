# app/schemas/food_item_schema.py
from typing import Literal

from pydantic import Field, computed_field

from app.schemas.base import AutoSchema

# ==========================================
#  [Request] 搜尋參數 (Query Params)
# ==========================================

class FoodSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 食物資料庫搜尋
    """
    keyword: str | None = Field(
        default=None,
        description="搜尋食物名稱與品牌"
    )
    scope: Literal["all", "mine", "smart"] = Field(
        default="all",
        description="搜尋範圍策略: smart (混合), mine (僅限自己), all (全部公開)"
    )
    page: int = Field(
        default=1,
        ge=1,
        description="當前頁碼 (從 1 開始)"
    )
    per_page: int = Field(
        default=20,
        ge=1,
        le=100,
        description="每頁顯示筆數 (最大 100)"
    )
    sort_by: Literal["updated_at", "created_at", "calories", "protein", "fat", "carbohydrates"] = Field(
        default="updated_at",
        description="排序基準欄位"
    )
    order: Literal["asc", "desc"] = Field(
        default="desc",
        description="排序方向"
    )


# ==========================================
#  [Request] 寫入/更新請求 (Input)
# ==========================================

class FoodCreate(AutoSchema):
    """
    [建立請求] 新增食物資料
    繼承 AutoSchema 可自動去除字串前後空白 (str_strip_whitespace=True)
    """
    # 基本資訊
    name: str = Field(..., min_length=1, max_length=100, description="食物名稱", examples=["大燕麥片"])
    brand: str | None = Field(None, max_length=50, description="品牌名稱", examples=["桂格"])
    description: str | None = Field(None, description="食物描述或備註")

    # 份量資訊 (必須大於 0)
    serving_amount: float = Field(1.0, gt=0, description="每份數量", examples=[100.0])
    serving_unit: str = Field("g", max_length=20, description="單位", examples=["g"])
    total_servings: float = Field(1.0, gt=0, description="包裝總份數 (參考用)", examples=[1.0])

    # 營養資訊 (基礎 - 不可為負)
    calories: float = Field(..., ge=0, description="熱量 (kcal)", examples=[378.0])
    protein: float = Field(..., ge=0, description="蛋白質 (g)", examples=[13.0])
    fat: float = Field(..., ge=0, description="脂肪總量 (g)", examples=[8.0])
    carbohydrates: float = Field(..., ge=0, description="碳水總量 (g)", examples=[67.0])

    # 營養資訊 (詳細 - 選填)
    sodium: float | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: float | None = Field(None, ge=0, description="糖 (g)")
    fiber: float | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: float | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: float | None = Field(None, ge=0, description="反式脂肪 (g)")


class FoodUpdate(AutoSchema):
    """
    [更新請求] 修改食物資料 (全選填)
    未傳入的欄位將保持原值
    """
    name: str | None = Field(None, max_length=100, description="食物名稱")
    brand: str | None = Field(None, max_length=50, description="品牌名稱")
    description: str | None = Field(None, description="食物描述或備註")

    serving_amount: float | None = Field(None, gt=0, description="每份數量")
    serving_unit: str | None = Field(None, max_length=20, description="單位")
    total_servings: float | None = Field(None, gt=0, description="包裝總份數")

    calories: float | None = Field(None, ge=0, description="熱量 (kcal)")
    protein: float | None = Field(None, ge=0, description="蛋白質 (g)")
    fat: float | None = Field(None, ge=0, description="脂肪總量 (g)")
    carbohydrates: float | None = Field(None, ge=0, description="碳水總量 (g)")

    sodium: float | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: float | None = Field(None, ge=0, description="糖 (g)")
    fiber: float | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: float | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: float | None = Field(None, ge=0, description="反式脂肪 (g)")


# ==========================================
#  [Response] 讀取回傳 (Output)
# ==========================================

class FoodRead(AutoSchema):
    """
    [回傳格式] 食物資料與營養素 (包含前端顯示用屬性)
    """
    id: int = Field(..., description="系統食物 ID")
    name: str = Field(..., description="食物名稱")
    brand: str | None = Field(None, description="品牌名稱")
    description: str | None = Field(None, description="食物描述或備註")

    # 份量資訊
    serving_amount: float = Field(..., description="每份數量")
    serving_unit: str = Field(..., description="單位")
    total_servings: float = Field(..., description="本包裝含幾份")

    # 營養資訊 (基礎)
    calories: float = Field(..., description="熱量 (kcal)")
    protein: float = Field(..., description="蛋白質 (g)")
    fat: float = Field(..., description="脂肪總量 (g)")
    carbohydrates: float = Field(..., description="碳水總量 (g)")

    # 營養資訊 (詳細)
    saturated_fat: float | None = Field(None, description="飽和脂肪 (g)")
    trans_fat: float | None = Field(None, description="反式脂肪 (g)")
    sugar: float | None = Field(None, description="糖 (g)")
    fiber: float | None = Field(None, description="膳食纖維 (g)")
    sodium: float | None = Field(None, description="鈉 (mg)")

    # 權限與來源 (對應 Repo 邏輯)
    is_public: bool = Field(..., description="是否公開至全域食物庫")
    creator_id: int | None = Field(None, description="建立者 ID")
    parent_id: int | None = Field(None, description="來源食物 ID (若是由其他食物 Fork 而來)")

    # 🔥 [Computed] 前端顯示用的標題
    @computed_field
    def display_title(self) -> str:
        """
        組合品牌與名稱，方便前端列表顯示
        Example: "桂格 大燕麥片"
        """
        brand_str = f"{self.brand} " if self.brand else ""
        return f"{brand_str}{self.name}"
