from datetime import date, datetime
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import MealSessionStatus, MealType
from app.shared.date_range import SupportedDate, validate_date_range_order
from app.shared.schema_validators import reject_explicit_null_fields

_MEAL_TYPE_DESC = f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})"
# 時間規則（截止不晚於取餐開始、取餐在供餐日當天、截止晚於現在）需要合併既有值或比較現在，由 Service 檢查
_CUTOFF_DESC = "餐次收單截止 (最晚付款完成時間)；須含時區，不晚於取餐開始，有變動時須晚於現在"
_PICKUP_START_DESC = "可取餐區間開始；須含時區，台北時間須在供餐日當天"
_PICKUP_END_DESC = "可取餐區間結束；須含時區，晚於取餐開始，台北時間須在供餐日當天"


class AdminMealSessionListParams(AutoSchema):
    """[Admin 查詢參數] 訂購餐次列表；已刪除的不列出，已取消的仍列出。"""

    start_date: SupportedDate | None = Field(default=None, description="供餐日起日 (含，格式 YYYY-MM-DD)")
    end_date: SupportedDate | None = Field(
        default=None, description="供餐日迄日 (含，格式 YYYY-MM-DD)；不可早於 start_date"
    )
    status: MealSessionStatus | None = Field(default=None, description="狀態；未提供時查詢全部")
    meal_type: MealType | None = Field(default=None, description=f"{_MEAL_TYPE_DESC}；未提供時查詢全部")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    order: Literal["asc", "desc"] = Field(
        default="desc", description="依供餐日排序；同一天依取餐開始時間，再依 id，方向相同"
    )

    @model_validator(mode="after")
    def validate_date_range(self) -> AdminMealSessionListParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class MealSessionCreate(AutoSchema):
    """[Admin 建立請求] 新增訂購餐次；一律從草稿開始，不能指定狀態。"""

    service_date: SupportedDate = Field(..., description="供餐日 (台北曆日，格式 YYYY-MM-DD)")
    meal_type: MealType = Field(..., description=_MEAL_TYPE_DESC)
    order_cutoff_at: AwareDatetime = Field(..., description=_CUTOFF_DESC)
    pickup_start_at: AwareDatetime = Field(..., description=_PICKUP_START_DESC)
    pickup_end_at: AwareDatetime = Field(..., description=_PICKUP_END_DESC)


class MealSessionUpdate(AutoSchema):
    """[Admin 更新請求] 部分修改訂購餐次；欄位皆不可為 null。發布後只能改三個時間，已取消的不能修改。"""

    service_date: SupportedDate | None = Field(
        default=None,
        description="供餐日 (台北曆日)；只有草稿能改",
        json_schema_extra=omit_null_in_json_schema,
    )
    meal_type: MealType | None = Field(
        default=None,
        description=f"{_MEAL_TYPE_DESC}；只有草稿能改",
        json_schema_extra=omit_null_in_json_schema,
    )
    order_cutoff_at: AwareDatetime | None = Field(
        default=None, description=_CUTOFF_DESC, json_schema_extra=omit_null_in_json_schema
    )
    pickup_start_at: AwareDatetime | None = Field(
        default=None, description=_PICKUP_START_DESC, json_schema_extra=omit_null_in_json_schema
    )
    pickup_end_at: AwareDatetime | None = Field(
        default=None, description=_PICKUP_END_DESC, json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> MealSessionUpdate:
        reject_explicit_null_fields(
            self, ("service_date", "meal_type", "order_cutoff_at", "pickup_start_at", "pickup_end_at")
        )
        return self


class MealSessionRead(AutoSchema):
    """[回傳格式] 訂購餐次（後臺）"""

    id: int = Field(..., description="訂購餐次 ID")
    service_date: date = Field(..., description="供餐日 (台北曆日)")
    meal_type: MealType = Field(..., description=_MEAL_TYPE_DESC)
    status: MealSessionStatus = Field(
        ..., description="狀態 (draft=草稿, published=已發布, closed=已收單, cancelled=已取消)"
    )
    order_cutoff_at: datetime = Field(..., description="餐次收單截止 (UTC)")
    pickup_start_at: datetime = Field(..., description="可取餐區間開始 (UTC)")
    pickup_end_at: datetime = Field(..., description="可取餐區間結束 (UTC)")
    is_accepting_orders: bool = Field(..., description="接單中：status 為 published 且現在早於收單截止 (讀取當下推導)")
    created_at: datetime = Field(..., description="建立時間 (UTC)")
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)")
