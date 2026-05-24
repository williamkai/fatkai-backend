from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import Field, computed_field, field_validator

from app.shared.base_schema import AutoSchema
from app.shared.constants import FinanceGoalStatus

GoalStatusValue = Literal["active", "completed", "archived"]


class GoalCreate(AutoSchema):
    """[建立請求] 新增財務目標"""

    name: str = Field(..., min_length=1, max_length=100, description="目標名稱", examples=["出國旅遊基金"])
    target_amount: Decimal = Field(..., gt=0, description="目標金額", examples=["50000.00"])
    target_date: date | None = Field(None, description="預計達成日期（選填）")
    note: str | None = Field(None, max_length=500, description="備註")
    client_uuid: str = Field(
        default_factory=lambda: str(uuid4()),
        description="客戶端唯一識別碼（Android 離線同步用；Web 端自動產生）",
    )


class GoalUpdate(AutoSchema):
    """[更新請求] 修改財務目標 (全選填)"""

    name: str | None = Field(None, min_length=1, max_length=100, description="目標名稱")
    target_amount: Decimal | None = Field(None, gt=0, description="目標金額")
    target_date: date | None = Field(None, description="預計達成日期")
    note: str | None = Field(None, max_length=500, description="備註")
    status: GoalStatusValue | None = Field(None, description="目標狀態（可手動標記為 completed / cancelled）")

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


class GoalRead(AutoSchema):
    """[回傳格式] 財務目標詳細資訊"""

    id: int = Field(..., description="目標 ID")
    name: str = Field(..., description="目標名稱")
    target_amount: Decimal = Field(..., description="目標金額")
    current_amount: Decimal = Field(..., description="目前累積金額（由關聯交易自動維護）")
    target_date: date | None = Field(None, description="預計達成日期")
    status: str = Field(..., description="目標狀態 (active/completed/cancelled)")
    note: str | None = Field(None, description="備註")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")

    @computed_field
    def progress_percentage(self) -> float:
        """達成百分比（0.0 ~ 100.0，超額時上限 100.0）"""
        if self.target_amount <= 0:
            return 0.0
        pct = float(self.current_amount / self.target_amount) * 100
        return min(round(pct, 1), 100.0)
