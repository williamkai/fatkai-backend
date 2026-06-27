from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import Field, computed_field, field_validator

from app.features.finance.schemas.account_schema import AccountBriefRead
from app.shared.base_schema import AutoSchema
from app.shared.constants import FinanceGoalStatus
from app.shared.numeric import ApiDecimal, decimal_round, to_decimal

GoalStatusValue = Literal["active", "completed", "archived"]


class GoalCreate(AutoSchema):
    """[建立請求] 新增財務目標"""

    name: str = Field(..., min_length=1, max_length=100, description="目標名稱", examples=["出國旅遊基金"])
    target_amount: ApiDecimal = Field(..., gt=0, description="目標金額", examples=[50000.00])
    linked_account_id: int | None = Field(
        None,
        description="綁定帳戶 ID（選填）。設定後目標進度 = 帳戶餘額，適合有專屬儲蓄/投資帳戶的目標",
    )
    target_date: date | None = Field(None, description="預計達成日期（選填）")
    note: str | None = Field(None, max_length=500, description="備註")
    client_uuid: str = Field(
        default_factory=lambda: str(uuid4()),
        description="客戶端唯一識別碼（Android 離線同步用；Web 端自動產生）",
    )


class GoalUpdate(AutoSchema):
    """[更新請求] 修改財務目標 (全選填)"""

    name: str | None = Field(None, min_length=1, max_length=100, description="目標名稱")
    target_amount: ApiDecimal | None = Field(None, gt=0, description="目標金額")
    linked_account_id: int | None = Field(
        None,
        description="綁定帳戶 ID（設定為 null 可解除綁定）",
    )
    target_date: date | None = Field(None, description="預計達成日期")
    note: str | None = Field(None, max_length=500, description="備註")
    status: GoalStatusValue | None = Field(None, description="目標狀態（可手動標記為 completed / archived）")

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str | None) -> str | None:
        if v is None:
            return v
        valid = {s.value for s in FinanceGoalStatus}
        if v not in valid:
            msg = f"status 必須為 {', '.join(sorted(valid))} 之一"
            raise ValueError(msg)
        return v


class GoalProgressUpdate(AutoSchema):
    """[更新請求] 手動設定無綁帳戶目標的進度金額"""

    current_amount: ApiDecimal = Field(
        ...,
        ge=0,
        description="直接設定目前進度金額（僅適用於無綁定帳戶的目標）",
    )


class GoalRead(AutoSchema):
    """[回傳格式] 財務目標詳細資訊"""

    id: int = Field(..., description="目標 ID")
    name: str = Field(..., description="目標名稱")
    target_amount: ApiDecimal = Field(..., description="目標金額")
    current_amount: ApiDecimal = Field(
        ...,
        description="目前累積金額（linked_account_id 設定時 = 帳戶餘額；否則由關聯交易累計）",
    )
    linked_account_id: int | None = Field(None, description="綁定帳戶 ID")
    linked_account: AccountBriefRead | None = Field(None, description="綁定帳戶摘要")
    target_date: date | None = Field(None, description="預計達成日期")
    status: str = Field(..., description="目標狀態 (active/completed/archived)")
    note: str | None = Field(None, description="備註")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")

    @computed_field
    def progress_percentage(self) -> float:
        """達成百分比（0.0 ~ 100.0，超額時上限 100.0）"""
        if self.target_amount <= 0:
            return 0.0
        pct = decimal_round(to_decimal(self.current_amount) / to_decimal(self.target_amount) * Decimal(100), 1)
        return float(min(pct, Decimal(100)))
