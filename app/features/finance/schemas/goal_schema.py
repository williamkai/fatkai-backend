from datetime import date, datetime
from decimal import Decimal
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, computed_field, model_validator

from app.features.finance.schemas._decimal_types import FinanceAmount
from app.features.finance.schemas.account_schema import AccountBriefRead
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import FinanceGoalStatus
from app.shared.numeric import ApiDecimal, decimal_round, to_decimal
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class GoalCreate(AutoSchema):
    """[建立請求] 新增財務目標"""

    name: str = Field(..., min_length=1, max_length=100, description="目標名稱", examples=["出國旅遊基金"])
    target_amount: FinanceAmount = Field(..., gt=0, description="目標金額", examples=[50000.00])
    linked_account_id: int = Field(
        ...,
        description="綁定葉子帳戶 ID（須為 is_leaf=true 的平鋪帳或子帳）。目標進度 = 帳戶餘額。",
    )
    target_date: date | None = Field(None, description="預計達成日期（選填）")
    note: str | None = Field(None, max_length=500, description="備註")
    client_uuid: ClientUuid = Field(default_factory=uuid4)


class GoalUpdate(AutoSchema):
    """[更新請求] 修改財務目標 (全選填)"""

    name: str | None = Field(
        None, min_length=1, max_length=100, description="目標名稱", json_schema_extra=omit_null_in_json_schema
    )
    target_amount: FinanceAmount | None = Field(
        None, gt=0, description="目標金額", json_schema_extra=omit_null_in_json_schema
    )
    linked_account_id: int | None = Field(
        None,
        description="綁定葉子帳戶 ID（不可設為 null 解除綁定）",
        json_schema_extra=omit_null_in_json_schema,
    )
    target_date: date | None = Field(None, description="預計達成日期")
    note: str | None = Field(None, max_length=500, description="備註")
    status: FinanceGoalStatus | None = Field(
        None,
        description=(
            "目標狀態。只有 archived 由使用者手動設定；未封存時 active／completed 一律依綁定帳戶餘額推導，"
            "送 completed 但餘額未達標仍會回 active"
        ),
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> GoalUpdate:
        reject_explicit_null_fields(
            self,
            ("name", "target_amount", "linked_account_id", "status"),
        )
        return self


class GoalRead(AutoSchema):
    """[回傳格式] 財務目標詳細資訊"""

    id: int = Field(..., description="目標 ID")
    client_uuid: ClientUuid
    name: str = Field(..., description="目標名稱")
    target_amount: ApiDecimal = Field(..., description="目標金額")
    current_amount: ApiDecimal = Field(
        ...,
        description="目前累積金額（= 綁定帳戶餘額快取）",
    )
    linked_account_id: int = Field(..., description="綁定葉子帳戶 ID")
    linked_account: AccountBriefRead | None = Field(None, description="綁定帳戶摘要")
    target_date: date | None = Field(None, description="預計達成日期")
    status: FinanceGoalStatus = Field(..., description="目標狀態 (active/completed/archived)")
    note: str | None = Field(None, description="備註")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")

    @computed_field
    def progress_percentage(self) -> float:
        """達成百分比（0.0 ~ 100.0，超額時上限 100.0）"""
        if self.target_amount <= 0:
            return 0.0
        pct = decimal_round(to_decimal(self.current_amount) / to_decimal(self.target_amount) * Decimal(100), 1)
        return float(min(max(pct, Decimal(0)), Decimal(100)))


class GoalSyncParams(AutoSchema):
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


class GoalSyncRead(GoalRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )
