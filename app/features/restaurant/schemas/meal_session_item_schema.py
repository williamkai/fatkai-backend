from datetime import datetime

from pydantic import Field, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.schema_validators import reject_explicit_null_fields

# 份數範圍只在 API 檢查；DB 只擋負數，留給第 7 批無法供餐取消調降（issue #19 第 7 節）
_CAPACITY_MIN = 1
_CAPACITY_MAX = 9999
# 「不得低於已售＋有效保留」需要比對既有值與購物車，由 Service 檢查
_CAPACITY_DESC = "餐次備料量 (可售份數，1～9,999)；減少時不得低於已售與有效保留份數的合計"
_OPEN_FOR_NEW_DESC = "是否開放新增；false 為停止新增，已加入購物車與已售者不受影響"


class MealSessionItemCreate(AutoSchema):
    """[Admin 建立請求] 把 Menu Item 加入訂購餐次；一律開放新增，已售份數為 0。"""

    menu_item_id: int = Field(..., description="Menu Item ID；須啟用中且未刪除，同一餐次不可重複")
    capacity: int = Field(..., ge=_CAPACITY_MIN, le=_CAPACITY_MAX, description=_CAPACITY_DESC, examples=[30])


class MealSessionItemUpdate(AutoSchema):
    """[Admin 更新請求] 修改份數或停止新增；欄位皆不可為 null，不能更換 Menu Item。"""

    capacity: int | None = Field(
        default=None,
        ge=_CAPACITY_MIN,
        le=_CAPACITY_MAX,
        description=_CAPACITY_DESC,
        json_schema_extra=omit_null_in_json_schema,
    )
    is_open_for_new: bool | None = Field(
        default=None, description=_OPEN_FOR_NEW_DESC, json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> MealSessionItemUpdate:
        reject_explicit_null_fields(self, ("capacity", "is_open_for_new"))
        return self


class MenuItemBriefRead(AutoSchema):
    """[回傳格式] 餐次備料量中的 Menu Item 摘要；價格與圖片是 Menu Item 目前的值，Order 結帳時才快照。"""

    id: int = Field(..., description="Menu Item ID")
    name: str = Field(..., description="菜色名稱")
    price: int = Field(..., description="每份價格 (整數元)")
    image_url: str | None = Field(..., description="代表圖片公開網址 (相對路徑)；沒有圖片時為 null")
    is_active: bool = Field(..., description="是否啟用；停用不影響已加入餐次的銷售")
    is_deleted: bool = Field(..., description="是否已刪除；已刪除的 Menu Item 仍會列在原本使用它的餐次中")


class MealSessionItemRead(AutoSchema):
    """[回傳格式] 餐次備料量（後臺）"""

    id: int = Field(..., description="餐次備料量 ID")
    meal_session_id: int = Field(..., description="訂購餐次 ID")
    menu_item: MenuItemBriefRead = Field(..., description="Menu Item 摘要")
    capacity: int = Field(..., description="餐次備料量 (可售份數)")
    sold_qty: int = Field(..., description="已售份數 (付款成功時累加)")
    reserved_qty: int = Field(
        ..., ge=0, description="有效保留量 (有效購物車中的份數合計)；份數下限為 max(1, sold_qty + reserved_qty)"
    )
    is_open_for_new: bool = Field(..., description="是否開放新增 (false=停止新增)")
    created_at: datetime = Field(..., description="建立時間 (UTC)")
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)")
