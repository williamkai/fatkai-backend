from datetime import date, datetime
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, computed_field, model_validator

from app.features.nutrition.schemas._decimal_types import ServingApiDecimal
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import DIET_LOG_BATCH_MAX_ITEMS, MealType
from app.shared.date_range import validate_date_range_order
from app.shared.numeric import ApiDecimal
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class DietLogCreate(AutoSchema):
    """[新增請求] 建立飲食紀錄"""

    food_item_id: int = Field(..., description="食物資料庫 ID", examples=[10])
    serving_count: ServingApiDecimal = Field(
        ...,
        gt=0,
        description="攝取份數 (必須大於 0；超過 2 位小數時四捨五入)",
        examples=[1.00],
    )
    meal_type: MealType = Field(
        ...,
        description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})",
        examples=[MealType.LUNCH],
    )
    record_at: datetime | None = Field(None, description="用餐時間 (未填則預設為當前 UTC 瞬間；查詢分組依台北曆日)")
    client_uuid: ClientUuid = Field(default_factory=uuid4)


class DietLogBatchCreate(AutoSchema):
    """[建立請求] 批量新增"""

    items: list[DietLogCreate] = Field(
        ...,
        min_length=1,
        max_length=DIET_LOG_BATCH_MAX_ITEMS,
        description=f"要批量新增的飲食紀錄列表（最多 {DIET_LOG_BATCH_MAX_ITEMS} 筆）",
    )


class DietLogSyncParams(AutoSchema):
    """[搜尋參數封裝] PWA 離線本地鏡像的增量同步查詢"""

    since: AwareDatetime | None = Field(
        default=None,
        title="同步游標",
        description="只回傳 updated_at 晚於此時間的紀錄（含已刪除）；未填代表裝置尚無本地鏡像，回傳全部歷史",
    )
    page: int = Field(default=1, ge=1, title="頁碼")
    after_id: SyncAfterId
    per_page: int = Field(default=100, ge=1, le=200, title="每頁筆數")

    @model_validator(mode="after")
    def validate_cursor(self) -> Self:
        validate_sync_cursor(self.since, self.after_id)
        return self


class DietLogSearchParams(AutoSchema):
    """[搜尋參數封裝] 飲食紀錄搜尋"""

    start_date: date | None = Field(default=None, title="起始日期", description="格式: YYYY-MM-DD")
    end_date: date | None = Field(default=None, title="結束日期", description="格式: YYYY-MM-DD")
    meal_type: MealType | None = Field(default=None, title="餐別篩選")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")

    @model_validator(mode="after")
    def validate_date_range(self) -> DietLogSearchParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class DietLogSummaryParams(AutoSchema):
    """[統計參數封裝] 取得飲食統計數據"""

    start_date: date = Field(..., title="起始日期", description="統計開始日 (YYYY-MM-DD)")
    end_date: date = Field(..., title="結束日期", description="統計結束日 (YYYY-MM-DD)")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")

    @model_validator(mode="after")
    def validate_date_range(self) -> DietLogSummaryParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class DietLogDashboardParams(AutoSchema):
    """[查詢參數封裝] 取得單日飲食儀表板"""

    target_date: date = Field(
        ..., title="查詢日期", description="欲查詢的目標日期 (YYYY-MM-DD)", examples=["2026-04-01"]
    )


class DietLogRead(AutoSchema):
    """[回傳格式] 單筆飲食紀錄詳情 (含快照數據)"""

    id: int = Field(..., description="紀錄 ID")
    food_item_id: int | None = Field(None, description="原始食物 ID (若原始食物被刪除則為 null)")
    record_at: datetime = Field(..., description="紀錄時間點 (DB 存 UTC timestamptz；分組依台北曆日)")
    meal_type: MealType = Field(..., description=f"餐別 ({', '.join(f'{m.value}={m.label}' for m in MealType)})")
    serving_count: ApiDecimal = Field(..., description="攝取份數")
    snapshot_food_name: str = Field(..., description="食物名稱 (快照)")
    snapshot_brand: str | None = Field(None, description="品牌 (快照)")
    snapshot_unit: str | None = Field(None, description="單位 (快照)")
    logged_calories: ApiDecimal = Field(..., description="總熱量 (kcal)")
    logged_protein: ApiDecimal = Field(..., description="總蛋白質 (g)")
    logged_fat: ApiDecimal = Field(..., description="總脂肪 (g)")
    logged_carbs: ApiDecimal = Field(..., description="總碳水 (g)")
    logged_sodium: ApiDecimal = Field(..., description="總鈉 (mg)")
    client_uuid: ClientUuid
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")

    @computed_field
    def meal_type_label(self) -> str:
        """中文餐別名稱，供前端直接顯示"""
        return self.meal_type.label

    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.snapshot_brand} " if self.snapshot_brand else ""
        return f"{brand_str}{self.snapshot_food_name} (x{self.serving_count})"


class DietLogSyncRead(DietLogRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )


class DailySummary(AutoSchema):
    """[統計格式] 區間營養攝取總結"""

    target_date: date = Field(..., description="紀錄日期")
    total_calories: ApiDecimal = Field(..., description="總熱量 (kcal)")
    total_protein: ApiDecimal = Field(..., description="總蛋白質 (g)")
    total_fat: ApiDecimal = Field(..., description="總脂肪 (g)")
    total_carbohydrates: ApiDecimal = Field(..., description="總碳水 (g)")
    total_sodium: ApiDecimal = Field(..., description="總鈉 (mg)")
    record_count: int = Field(
        ...,
        description="該曆日 diet_logs 列數；批次／多食材會放大，不適合作為紀錄品質指標",
    )


class DietLogUpdate(AutoSchema):
    """[更新請求] 修改飲食紀錄"""

    serving_count: ServingApiDecimal | None = Field(None, gt=0, description="新的攝取份數（超過 2 位小數時四捨五入）")
    meal_type: MealType | None = Field(None, description="新的餐別", json_schema_extra=omit_null_in_json_schema)
    record_at: datetime | None = Field(None, description="新的用餐時間", json_schema_extra=omit_null_in_json_schema)

    @model_validator(mode="before")
    @classmethod
    def strip_explicit_null_patch_fields(cls, data: object) -> object:
        """PATCH 若 explicit null，視同 omit（避免 service 將 null 轉成 0）。"""
        if not isinstance(data, dict):
            return data
        cleaned = dict(data)
        if cleaned.get("serving_count") is None:
            cleaned.pop("serving_count", None)
        return cleaned

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> DietLogUpdate:
        reject_explicit_null_fields(self, ("meal_type", "record_at"))
        return self


class DietLogAnalyticsParams(AutoSchema):
    """[查詢參數] 飲食分析區間（曆日，台北語意與紀錄彙總一致）"""

    start_date: date = Field(..., title="起始日期", description="YYYY-MM-DD（含）")
    end_date: date = Field(..., title="結束日期", description="YYYY-MM-DD（含）")

    @model_validator(mode="after")
    def validate_date_range(self) -> DietLogAnalyticsParams:
        validate_date_range_order(self.start_date, self.end_date)
        # 曆日數（含首尾）
        span_days = (self.end_date - self.start_date).days + 1
        if span_days > 365:
            raise ValueError("查詢區間不可超過 365 個曆日")
        return self


class DietLogAnalyticsDailyRow(AutoSchema):
    """[分析回傳] 單一曆日營養加總（不含紀錄筆數）。"""

    target_date: date = Field(..., description="紀錄曆日（台北時區）")
    total_calories: ApiDecimal = Field(..., description="該曆日總熱量 (kcal)")
    total_protein: ApiDecimal = Field(..., description="該曆日總蛋白質 (g)")
    total_fat: ApiDecimal = Field(..., description="該曆日總脂肪 (g)")
    total_carbohydrates: ApiDecimal = Field(..., description="該曆日總碳水 (g)")
    total_sodium: ApiDecimal = Field(..., description="該曆日總鈉 (mg)")


class DietLogAnalyticsRangeMeta(AutoSchema):
    """[分析回傳] 查詢區間資訊（供前端標題與快取）"""

    start_date: date = Field(..., description="請求的起始曆日")
    end_date: date = Field(..., description="請求的結束曆日")
    calendar_day_count: int = Field(..., ge=1, description="區間內曆日天數（含首尾），用於覆蓋率分母")
    logged_day_count: int = Field(..., ge=0, description="至少有 1 筆飲食紀錄的曆日數")
    log_coverage_ratio: float | None = Field(
        None,
        ge=0,
        le=1,
        description="logged_day_count / calendar_day_count；無曆日時為 null",
    )


class DietLogAnalyticsStats(AutoSchema):
    """
    [分析回傳] 整段查詢區間的習慣面彙總。
    平均類分母一律為「查詢區間內、有紀錄的曆日數」；無紀錄日時各平均為 null。
    """

    avg_calories_per_logged_day: ApiDecimal | None = Field(
        default=None, description="整段區間：有紀錄日的平均熱量 (kcal/天)"
    )
    avg_protein_per_logged_day: ApiDecimal | None = Field(default=None, description="有紀錄日的平均蛋白質 (g/天)")
    avg_fat_per_logged_day: ApiDecimal | None = Field(default=None, description="有紀錄日的平均脂肪 (g/天)")
    avg_carbohydrates_per_logged_day: ApiDecimal | None = Field(default=None, description="有紀錄日的平均碳水 (g/天)")
    avg_sodium_per_logged_day: ApiDecimal | None = Field(default=None, description="有紀錄日的平均鈉 (mg/天)")


class DietLogAnalyticsMonthBucket(AutoSchema):
    """[分析回傳] 依曆月彙總：以覆蓋率與「有紀錄日平均」做跨月比較。"""

    year: int = Field(..., ge=1900, description="曆年")
    month: int = Field(..., ge=1, le=12, description="曆月")
    calendar_day_count: int = Field(
        ..., ge=1, le=31, description="該曆月在查詢區間內的曆日數（含首尾；邊界月可能 < 當月天數）"
    )
    logged_day_count: int = Field(..., ge=0, description="該月至少有 1 筆紀錄的曆日數")
    log_coverage_ratio: float | None = Field(
        None,
        ge=0,
        le=1,
        description="logged_day_count / calendar_day_count；無曆日時為 null",
    )

    avg_calories_per_logged_day: ApiDecimal | None = Field(
        None, description="該月：有紀錄日的平均熱量 (kcal/天)；該月無紀錄日時為 null"
    )
    avg_protein_per_logged_day: ApiDecimal | None = Field(None, description="該月：有紀錄日的平均蛋白質 (g/天)")
    avg_fat_per_logged_day: ApiDecimal | None = Field(None, description="該月：有紀錄日的平均脂肪 (g/天)")
    avg_carbohydrates_per_logged_day: ApiDecimal | None = Field(None, description="該月：有紀錄日的平均碳水 (g/天)")
    avg_sodium_per_logged_day: ApiDecimal | None = Field(None, description="該月：有紀錄日的平均鈉 (mg/天)")


class DietLogAnalyticsResponse(AutoSchema):
    """[分析回傳] 飲食分析一覽（單次請求、不分頁）"""

    meta: DietLogAnalyticsRangeMeta
    daily: list[DietLogAnalyticsDailyRow] = Field(
        default_factory=list,
        description="每日一列，僅含「該曆日至少 1 筆紀錄」者；依 target_date 新→舊（與 repo order_by 一致）",
    )
    stats: DietLogAnalyticsStats
    by_month: list[DietLogAnalyticsMonthBucket] = Field(
        default_factory=list,
        description="僅包含有紀錄的曆月，依 (year, month) 排序；圖表若要連續月份可前端補 0",
    )
