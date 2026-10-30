from __future__ import annotations

from datetime import date, datetime
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, field_validator, model_validator

from app.features.life_calculator.schemas._validators import reject_future_birthday
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import Gender
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class LifeCalculatorPersonSyncParams(AutoSchema):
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


class LifeCalculatorPersonCreate(AutoSchema):
    """[新增請求] 建立人生計算器追蹤對象"""

    relation_label: str = Field(..., min_length=1, max_length=50, description="關係/稱謂", examples=["自己", "媽媽"])
    birthday: date = Field(..., description="生日")
    gender: Gender | None = Field(None, description="性別，供之後平均餘命查表使用")
    expected_age: int | None = Field(
        None,
        ge=1,
        le=150,
        description="手動覆寫的預計壽命（歲）；不填則前端改用內政部簡易生命表的性別平均餘命預設值",
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @field_validator("birthday")
    @classmethod
    def validate_birthday_not_in_future(cls, value: date) -> date:
        return reject_future_birthday(value) or value


class LifeCalculatorPersonUpdate(AutoSchema):
    """[更新請求] 修改人生計算器追蹤對象"""

    relation_label: str | None = Field(
        None, min_length=1, max_length=50, description="關係/稱謂", json_schema_extra=omit_null_in_json_schema
    )
    birthday: date | None = Field(None, description="生日", json_schema_extra=omit_null_in_json_schema)
    gender: Gender | None = Field(None, description="性別")
    expected_age: int | None = Field(None, ge=1, le=150, description="手動覆寫的預計壽命（歲）")

    @field_validator("birthday")
    @classmethod
    def validate_birthday_not_in_future(cls, value: date | None) -> date | None:
        return reject_future_birthday(value)

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> LifeCalculatorPersonUpdate:
        reject_explicit_null_fields(self, ("relation_label", "birthday"))
        return self


class LifeCalculatorPersonRead(AutoSchema):
    """[回傳格式] 單筆追蹤對象詳情"""

    id: int = Field(..., description="ID (用於更新/刪除 API)")
    client_uuid: ClientUuid
    relation_label: str = Field(..., description="關係/稱謂")
    birthday: date = Field(..., description="生日")
    gender: Gender | None = Field(None, description="性別")
    expected_age: int | None = Field(None, description="手動覆寫的預計壽命（歲），null 代表使用性別平均餘命預設值")
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")


class LifeCalculatorPersonSyncRead(LifeCalculatorPersonRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )
