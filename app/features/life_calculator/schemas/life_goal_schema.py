from __future__ import annotations

from datetime import date, datetime
from typing import Self
from uuid import uuid4

from pydantic import Field, model_validator

from app.features.life_calculator.constants import LIFE_CALCULATOR_INTEGER_MAX, LIFE_GOAL_NOTE_MAX_LENGTH
from app.features.life_calculator.schemas._types import LifeCalculatorRecordId
from app.features.life_calculator.schemas._validators import reject_explicit_null_fields
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import LifeGoalStatus
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class LifeGoalSearchParams(AutoSchema):
    """[搜尋參數封裝] 人生目標清單搜尋"""

    person_id: LifeCalculatorRecordId | None = Field(default=None, title="追蹤對象ID", description="不填代表不限對象")
    status: LifeGoalStatus | None = Field(default=None, title="目標狀態")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")


class LifeGoalSyncParams(AutoSchema):
    """[搜尋參數封裝] PWA 離線本地鏡像的增量同步查詢"""

    since: datetime | None = Field(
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


class LifeGoalCreate(AutoSchema):
    """[新增請求] 建立人生目標"""

    person_id: LifeCalculatorRecordId | None = Field(None, description="綁定的追蹤對象ID，不填代表自己的通用目標")
    title: str = Field(..., min_length=1, max_length=200, description="目標標題", examples=["學會彈鋼琴"])
    target_date: date | None = Field(None, description="目標日期")
    status: LifeGoalStatus = Field(LifeGoalStatus.NOT_STARTED, description="目標狀態")
    note: str | None = Field(None, max_length=LIFE_GOAL_NOTE_MAX_LENGTH, description="備註/進度紀錄")
    target_quantity: int | None = Field(
        None,
        gt=0,
        le=LIFE_CALCULATOR_INTEGER_MAX,
        description="量化目標總量（例如背 10000 個單字的 10000），不填代表此目標不量化",
    )
    current_quantity: int | None = Field(
        None, ge=0, le=LIFE_CALCULATOR_INTEGER_MAX, description="目前累積量；不填且有設定 target_quantity 時預設 0"
    )
    quantity_unit: str | None = Field(None, max_length=20, description="量化單位，例如：單字、公里、頁")
    quantity_step: int | None = Field(
        None, gt=0, le=LIFE_CALCULATOR_INTEGER_MAX, description="卡片快速加減量的步進值；不填且有量化時預設 1"
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @model_validator(mode="after")
    def normalize_quantity_fields(self) -> LifeGoalCreate:
        if self.target_quantity is None:
            self.current_quantity = None
            self.quantity_unit = None
            self.quantity_step = None
        else:
            if self.current_quantity is None:
                self.current_quantity = 0
            if self.quantity_step is None:
                self.quantity_step = 1
        return self


class LifeGoalUpdate(AutoSchema):
    """[更新請求] 修改人生目標"""

    person_id: LifeCalculatorRecordId | None = Field(None, description="綁定的追蹤對象ID")
    title: str | None = Field(
        None, min_length=1, max_length=200, description="目標標題", json_schema_extra=omit_null_in_json_schema
    )
    target_date: date | None = Field(None, description="目標日期")
    status: LifeGoalStatus | None = Field(None, description="目標狀態", json_schema_extra=omit_null_in_json_schema)
    note: str | None = Field(None, max_length=LIFE_GOAL_NOTE_MAX_LENGTH, description="備註/進度紀錄")
    target_quantity: int | None = Field(None, gt=0, le=LIFE_CALCULATOR_INTEGER_MAX, description="量化目標總量")
    current_quantity: int | None = Field(
        None, ge=0, le=LIFE_CALCULATOR_INTEGER_MAX, description="目前累積量（卡片快速加減量走這個欄位）"
    )
    quantity_unit: str | None = Field(None, max_length=20, description="量化單位")
    quantity_step: int | None = Field(None, gt=0, le=LIFE_CALCULATOR_INTEGER_MAX, description="卡片快速加減量的步進值")

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> LifeGoalUpdate:
        reject_explicit_null_fields(self, ("title", "status"))
        return self

    @model_validator(mode="after")
    def normalize_quantity_fields(self) -> LifeGoalUpdate:
        if "target_quantity" in self.model_fields_set and self.target_quantity is None:
            self.current_quantity = None
            self.quantity_unit = None
            self.quantity_step = None
        return self


class LifeGoalRead(AutoSchema):
    """[回傳格式] 單筆人生目標詳情"""

    id: int = Field(..., description="ID (用於更新/刪除 API)")
    client_uuid: ClientUuid
    person_id: int | None = Field(None, description="綁定的追蹤對象ID")
    title: str = Field(..., description="目標標題")
    target_date: date | None = Field(None, description="目標日期")
    status: LifeGoalStatus = Field(..., description="目標狀態")
    note: str | None = Field(None, description="備註/進度紀錄")
    target_quantity: int | None = Field(None, description="量化目標總量；null 代表此目標不量化")
    current_quantity: int | None = Field(None, description="目前累積量")
    quantity_unit: str | None = Field(None, description="量化單位")
    quantity_step: int | None = Field(None, description="卡片快速加減量的步進值")
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")


class LifeGoalSyncRead(LifeGoalRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )
