from datetime import date, datetime
from decimal import Decimal
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, field_validator, model_validator

from app.features.health.schemas._decimal_types import BodyMetricApiDecimal
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import ActivityLevel, BodyGoalType
from app.shared.date_range import validate_date_range_order
from app.shared.numeric import ApiDecimal
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class BodyMetricSearchParams(AutoSchema):
    """[搜尋參數封裝] 身體數據紀錄列表搜尋"""

    start_date: date | None = Field(default=None, title="起始日期", description="格式: YYYY-MM-DD")
    end_date: date | None = Field(default=None, title="結束日期", description="格式: YYYY-MM-DD")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")

    @model_validator(mode="after")
    def validate_date_range(self) -> BodyMetricSearchParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class BodyMetricLatestParams(AutoSchema):
    """[搜尋參數封裝] 取得最新身體數據快照"""

    as_of_date: date | None = Field(
        default=None,
        title="基準日期",
        description="尋找此日期(含)以前的最新紀錄。未填則預設為台北曆日今日",
        examples=["2026-04-01"],
    )


class BodyMetricSyncParams(AutoSchema):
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


class BodyMetricCreate(AutoSchema):
    """
    [新增請求] 建立身體數據紀錄
    前端只需傳入實測數據，BMR 與 TDEE 由後端 Service 自動計算。
    """

    record_date: date | None = Field(None, description="測量日期 (未填則預設為台北曆日今日)")
    weight: BodyMetricApiDecimal = Field(..., gt=0, description="體重 (kg)", examples=[70.50])
    height: BodyMetricApiDecimal | None = Field(None, gt=0, description="身高 (cm)", examples=[175.00])
    body_fat: BodyMetricApiDecimal | None = Field(None, ge=0, le=100, description="體脂率 (%)", examples=[15.50])
    activity_level: ActivityLevel | None = Field(
        None,
        description="活動量等級",
        examples=[ActivityLevel.MODERATE],
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @field_validator("weight", mode="after")
    @classmethod
    def reject_weight_rounded_to_zero(cls, value: Decimal) -> Decimal:
        # gt=0 作用於四捨五入前的輸入；小於 0.005 的值正規化後為 0，須在此補擋（與 Update 一致）
        if value <= 0:
            raise ValueError("weight 必須大於 0")
        return value


class BodyMetricUpdate(AutoSchema):
    """
    [更新請求] 修改身體數據紀錄

    測量日（record_date）建立後不可變更。

    更新 weight、height 或 activity_level 時，系統會重新計算
    BMR、TDEE 與 target_calories，但會沿用該筆紀錄原本的
    goal_type 與 calorie_offset 飲食計畫快照。
    """

    weight: BodyMetricApiDecimal | None = Field(
        None, gt=0, description="體重 (kg)", json_schema_extra=omit_null_in_json_schema
    )
    height: BodyMetricApiDecimal | None = Field(None, gt=0, description="身高 (cm)")
    body_fat: BodyMetricApiDecimal | None = Field(None, ge=0, le=100, description="體脂率 (%)")
    activity_level: ActivityLevel | None = Field(None, description="活動量等級")

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> BodyMetricUpdate:
        if "weight" in self.model_fields_set and self.weight is None:
            raise ValueError("weight 不可設為 null")
        return self


class BodyMetricRead(AutoSchema):
    """[回傳格式] 單筆身體數據紀錄詳情"""

    id: int = Field(..., description="紀錄 ID (用於更新/刪除 API)")
    client_uuid: ClientUuid
    record_date: date = Field(..., description="測量日期")
    weight: ApiDecimal = Field(..., description="體重 (kg)")
    height: ApiDecimal | None = Field(None, description="身高 (cm)")
    body_fat: ApiDecimal | None = Field(None, description="體脂率 (%)")
    activity_level: ActivityLevel | None = Field(
        None, description=f"活動量等級 ({', '.join(f'{a.value}={a.label}' for a in ActivityLevel)})"
    )
    bmr: ApiDecimal | None = Field(None, description="基礎代謝率 (kcal)")
    tdee: ApiDecimal | None = Field(None, description="總熱量消耗 (kcal)")
    goal_type: BodyGoalType = Field(
        BodyGoalType.MAINTAIN,
        description=f"飲食目標快照 ({', '.join(g.value for g in BodyGoalType)})",
    )
    calorie_offset: int = Field(0, description="熱量缺口快照 (kcal)")
    target_calories: ApiDecimal | None = Field(
        None,
        description="目標熱量 (kcal) = max(TDEE + calorie_offset, BMR)；TDEE 不可計算時為 None",
    )
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")


class BodyMetricSyncRead(BodyMetricRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )
