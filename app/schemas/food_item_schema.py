# app/schemas/food_item_schema.py
from pydantic import BaseModel, Field, computed_field

from app.schemas.base import AutoSchema


# --- [Read] 讀取用的 Schema ---
class FoodRead(AutoSchema):
    """
    [回傳格式] 食物資料與營養素 (包含前端顯示用屬性)
    """
    id: int = Field(..., description="系統食物 ID")
    name: str = Field(..., description="食物名稱", examples=["大燕麥片"])
    brand: str | None = Field(None, description="品牌名稱", examples=["桂格"])
    description: str | None = Field(None, description="食物描述或備註", examples=["富含膳食纖維的健康早餐"])

    # 份量資訊
    serving_amount: float = Field(..., description="每份數量", examples=[100.0])
    serving_unit: str = Field(..., description="單位", examples=["g", "ml", "份"])
    total_servings: float = Field(..., description="本包裝含幾份 (參考用)", examples=[1.0])

    # 營養資訊 (基礎)
    calories: float = Field(..., description="熱量 (kcal)", examples=[378.0])
    protein: float = Field(..., description="蛋白質 (g)", examples=[13.0])
    fat: float = Field(..., description="脂肪總量 (g)", examples=[8.0])
    carbohydrates: float = Field(..., description="碳水總量 (g)", examples=[67.0])

    # 營養資訊 (詳細)
    saturated_fat: float | None = Field(None, description="飽和脂肪 (g)")
    trans_fat: float | None = Field(None, description="反式脂肪 (g)")
    sugar: float | None = Field(None, description="糖 (g)")
    fiber: float | None = Field(None, description="膳食纖維 (g)", examples=[10.0])
    sodium: float | None = Field(None, description="鈉 (mg)")

    # 權限與來源
    is_public: bool = Field(..., description="是否公開至全域食物庫", examples=[True])
    creator_id: int | None = Field(None, description="建立者 ID (若為系統內建則為 Null)")
    parent_id: int | None = Field(None, description="來源食物 ID (若是由其他食物 Fork 而來)")

    # 圖片 (預留)
    # images: list[FileResourceRead] = []

    @computed_field
    def display_title(self) -> str:
        """前端顯示用的標題 (ex: 統一 牛肉麵)"""
        brand_str = f"{self.brand} " if self.brand else ""
        return f"{brand_str}{self.name}"


# --- [Create] 建立用的 Schema ---
class FoodCreate(BaseModel):
    """
    [建立請求] 新增食物資料
    """
    name: str = Field(..., min_length=1, max_length=100, description="食物名稱", examples=["大燕麥片"])
    brand: str | None = Field(None, max_length=50, description="品牌名稱", examples=["桂格"])
    description: str | None = Field(None, description="食物描述或備註")

    serving_amount: float = Field(1.0, gt=0, description="每份數量 (必須大於 0)", examples=[100.0])
    serving_unit: str = Field("g", max_length=20, description="單位", examples=["g"])
    total_servings: float = Field(1.0, gt=0, description="包裝總份數 (必須大於 0)", examples=[1.0])

    calories: float = Field(..., ge=0, description="熱量 (kcal，不可為負)", examples=[378.0])
    protein: float = Field(..., ge=0, description="蛋白質 (g，不可為負)", examples=[13.0])
    fat: float = Field(..., ge=0, description="脂肪總量 (g，不可為負)", examples=[8.0])
    carbohydrates: float = Field(..., ge=0, description="碳水總量 (g，不可為負)", examples=[67.0])

    # 選填營養素
    sodium: float | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: float | None = Field(None, ge=0, description="糖 (g)")
    fiber: float | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: float | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: float | None = Field(None, ge=0, description="反式脂肪 (g)")


# --- [Update] 更新用的 Schema (全選填) ---
class FoodUpdate(BaseModel):
    """
    [更新請求] 修改食物資料 (未填寫的欄位將保持原值)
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
