from datetime import datetime

from pydantic import Field

from app.features.restaurant.schemas.customer_menu_schema import CustomerMealSessionRead
from app.shared.base_schema import AutoSchema
from app.shared.numeric import ApiDecimal

# 單一菜色上限只在 API 檢查，等於 2-1 份數合計上限的最大值；實際能加多少由合計上限與可用量決定（issue #22 待決問題 3）
_QUANTITY_MAX = 99


class CartItemQuantityUpdate(AutoSchema):
    """[顧客請求] 設定一道菜在購物車中的份數；是「設成這個數字」，0 表示移除。"""

    quantity: int = Field(
        ...,
        ge=0,
        le=_QUANTITY_MAX,
        description="份數 (0～99)；0 表示移除。增加時受可用量、每人份數合計與購物車台數上限限制",
        examples=[2],
    )


class CartNutritionTotal(AutoSchema):
    """[回傳格式] 購物車營養加總 = Σ 每份營養素 × 份數；精度與 Menu Item 欄位相同。"""

    calories: ApiDecimal = Field(..., description="熱量合計 (kcal，1 位小數)")
    protein: ApiDecimal = Field(..., description="蛋白質合計 (g，2 位小數)")
    fat: ApiDecimal = Field(..., description="脂肪合計 (g，2 位小數)")
    carbohydrates: ApiDecimal = Field(..., description="碳水合計 (g，2 位小數)")
    sodium: ApiDecimal = Field(..., description="鈉合計 (mg，整數)")


class CartItemRead(AutoSchema):
    """[回傳格式] 購物車中的一道菜；價格與營養素是 Menu Item 目前的值，結帳時才快照。"""

    meal_session_item_id: int = Field(..., description="餐次備料量 ID；設定份數的路徑使用這個 id")
    menu_item_id: int = Field(..., description="Menu Item ID")
    name: str = Field(..., description="菜色名稱")
    image_url: str | None = Field(..., description="代表圖片公開網址 (相對路徑)；沒有圖片時為 null")
    price: int = Field(..., description="每份價格 (整數元)")
    quantity: int = Field(..., ge=1, description="份數")
    subtotal: int = Field(..., description="小計 = price × quantity (整數元)")
    calories: ApiDecimal = Field(..., description="每份熱量 (kcal，1 位小數)")
    protein: ApiDecimal = Field(..., description="每份蛋白質 (g，2 位小數)")
    fat: ApiDecimal = Field(..., description="每份脂肪 (g，2 位小數)")
    carbohydrates: ApiDecimal = Field(..., description="每份碳水 (g，2 位小數)")
    sodium: ApiDecimal = Field(..., description="每份鈉 (mg，整數)")
    is_open_for_new: bool = Field(..., description="是否開放新增；false 為已停止供應，只能減少")


class CartRead(AutoSchema):
    """[回傳格式] 本人在一個訂購餐次的有效購物車（顧客端）。"""

    id: int = Field(..., description="購物車 ID")
    meal_session: CustomerMealSessionRead = Field(..., description="所屬訂購餐次")
    expires_at: datetime = Field(..., description="保留到期時間 (UTC)；倒數以此為準，增刪修改不重設")
    items: list[CartItemRead] = Field(..., description="購物車明細，依菜單順序 (餐次備料量 id 遞增)")
    total_quantity: int = Field(..., ge=1, description="份數合計")
    total_amount: int = Field(..., description="金額合計 (整數元)")
    nutrition_total: CartNutritionTotal = Field(..., description="營養加總")


class MyCartsRead(AutoSchema):
    """[回傳格式] 本人所有有效購物車與每人上限用量（issue #22 待決問題 2）。"""

    carts: list[CartRead] = Field(
        ..., description="有效購物車，依供餐日、取餐開始、訂購餐次 id 排序；最多 10 台，不分頁"
    )
    active_cart_count: int = Field(..., ge=0, description="有效購物車台數")
    max_active_carts: int = Field(..., description="每人同時有效的購物車台數上限 (餐廳設定)")
    total_quantity: int = Field(..., ge=0, description="所有有效購物車的份數合計")
    max_total_quantity: int = Field(..., description="每人所有有效購物車的份數合計上限 (餐廳設定)")
