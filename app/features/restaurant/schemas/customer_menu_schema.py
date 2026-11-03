from datetime import date, datetime

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import MealType
from app.shared.numeric import ApiDecimal

_MEAL_TYPE_DESC = f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})"


class CustomerMealSessionListParams(AutoSchema):
    """[顧客查詢參數] 接單中的訂購餐次列表；排序固定，不提供篩選（issue #21 規則 3）。"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class CustomerMealSessionRead(AutoSchema):
    """[回傳格式] 訂購餐次（顧客端）；不含狀態與建立／更新時間這些營運資訊。"""

    id: int = Field(..., description="訂購餐次 ID")
    service_date: date = Field(..., description="供餐日 (台北曆日)")
    meal_type: MealType = Field(..., description=_MEAL_TYPE_DESC)
    order_cutoff_at: datetime = Field(..., description="餐次收單截止 (UTC)")
    pickup_start_at: datetime = Field(..., description="可取餐區間開始 (UTC)")
    pickup_end_at: datetime = Field(..., description="可取餐區間結束 (UTC)")
    is_accepting_orders: bool = Field(
        ..., description="接單中：已發布且現在早於收單截止 (讀取當下推導)；列表中一律為 true"
    )


class CustomerMenuEntryRead(AutoSchema):
    """[回傳格式] 菜單中的一道菜；價格與營養素是 Menu Item 目前的值，結帳時才快照。"""

    id: int = Field(..., description="餐次備料量 ID；加入購物車時使用")
    menu_item_id: int = Field(..., description="Menu Item ID")
    name: str = Field(..., description="菜色名稱")
    description: str | None = Field(..., description="菜色說明")
    price: int = Field(..., description="每份價格 (整數元)")
    image_url: str | None = Field(..., description="代表圖片公開網址 (相對路徑)；沒有圖片時為 null")
    calories: ApiDecimal = Field(..., description="每份熱量 (kcal，1 位小數)")
    protein: ApiDecimal = Field(..., description="每份蛋白質 (g，2 位小數)")
    fat: ApiDecimal = Field(..., description="每份脂肪 (g，2 位小數)")
    carbohydrates: ApiDecimal = Field(..., description="每份碳水 (g，2 位小數)")
    sodium: ApiDecimal = Field(..., description="每份鈉 (mg，整數)")
    is_open_for_new: bool = Field(..., description="是否開放新增；false 為已停止供應，不能加入")
    available_qty: int = Field(..., ge=0, description="可用量 (備料量扣除已售與有效保留，最低為 0)")


class CustomerMealSessionMenuRead(CustomerMealSessionRead):
    """[回傳格式] 訂購餐次的菜單（顧客端）；菜色依加入餐次的順序排列，已刪除的 Menu Item 不列出。"""

    items: list[CustomerMenuEntryRead] = Field(..., description="菜色列表 (每個餐次最多 50 道，不分頁)")
