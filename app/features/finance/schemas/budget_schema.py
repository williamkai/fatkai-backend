from datetime import date, datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator, model_validator

from app.features.finance.schemas.category_schema import CategoryBriefRead
from app.shared.base_schema import AutoSchema
from app.shared.constants import FinanceBudgetPeriodType
from app.shared.numeric import ApiDecimal

PeriodTypeValue = Literal["monthly", "yearly"]


class BudgetItemCreate(AutoSchema):
    """[子組件] 預算分類明細（建立時提供）"""

    category_id: int = Field(..., description="分類 ID")
    limit_amount: ApiDecimal = Field(..., gt=0, description="該分類的預算上限")


class BudgetCreate(AutoSchema):
    """[建立請求] 新增預算"""

    name: str = Field(..., min_length=1, max_length=100, description="預算名稱", examples=["生活費預算"])
    period_type: PeriodTypeValue = Field(
        default=FinanceBudgetPeriodType.MONTHLY.value,
        description=(
            f"預算週期類型 ({', '.join(t.value for t in FinanceBudgetPeriodType)})；"
            "monthly: billing_start_day 為每月起算日 (1~31)；"
            "yearly: billing_start_day 為起算月份 (1~12)"
        ),
        examples=["monthly"],
    )
    billing_start_day: int = Field(
        default=1,
        ge=1,
        le=31,
        description="每期起算日（monthly: 1~31；yearly: 1~12）",
        examples=[1],
    )
    total_limit_amount: ApiDecimal | None = Field(None, gt=0, description="總預算上限（選填，不設定則只追蹤各分類）")
    is_active: bool = Field(default=True, description="是否啟用此預算")
    items: list[BudgetItemCreate] = Field(default=[], description="預算分類明細列表")
    client_uuid: str = Field(
        default_factory=lambda: str(uuid4()),
        description="客戶端唯一識別碼（Android 離線同步用；Web 端自動產生）",
    )

    @field_validator("period_type")
    @classmethod
    def validate_period_type(cls, v: str) -> str:
        valid = {t.value for t in FinanceBudgetPeriodType}
        if v not in valid:
            msg = f"period_type 必須為 {', '.join(sorted(valid))} 之一"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def validate_billing_start_day_for_period(self) -> BudgetCreate:
        """yearly 模式的 billing_start_day 代表起算月份，必須介於 1~12。"""
        if self.period_type == FinanceBudgetPeriodType.YEARLY.value and self.billing_start_day > 12:
            raise ValueError("yearly 預算的 billing_start_day 代表起算月份，必須介於 1~12")
        return self


class BudgetUpdate(AutoSchema):
    """[更新請求] 修改預算資訊（全選填）。

    傳入 items 時會全量替換分類明細（先刪後建）；不傳代表不異動。
    """

    name: str | None = Field(None, min_length=1, max_length=100, description="預算名稱")
    billing_start_day: int | None = Field(None, ge=1, le=31, description="每期起算日")
    total_limit_amount: ApiDecimal | None = Field(None, gt=0, description="總預算上限")
    is_active: bool | None = Field(None, description="是否啟用")
    items: list[BudgetItemCreate] | None = Field(None, description="分類明細全量替換（None = 不變更）")


class BudgetItemRead(AutoSchema):
    """[子組件] 預算分類明細（回傳）"""

    id: int = Field(..., description="明細 ID")
    category_id: int = Field(..., description="分類 ID")
    category: CategoryBriefRead = Field(..., description="分類摘要")
    limit_amount: ApiDecimal = Field(..., description="預算上限")


class BudgetRead(AutoSchema):
    """[回傳格式] 預算詳細資訊"""

    id: int = Field(..., description="預算 ID")
    name: str = Field(..., description="預算名稱")
    period_type: str = Field(..., description="預算週期類型")
    billing_start_day: int = Field(..., description="每期起算日")
    total_limit_amount: ApiDecimal | None = Field(None, description="總預算上限")
    is_active: bool = Field(..., description="是否啟用")
    items: list[BudgetItemRead] = Field(default=[], description="分類預算明細")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class BudgetItemSummaryRead(AutoSchema):
    """[子組件] 預算摘要中的分類執行狀況"""

    category_id: int = Field(..., description="分類 ID")
    category: CategoryBriefRead = Field(..., description="分類摘要")
    limit_amount: ApiDecimal = Field(..., description="預算上限")
    spent_amount: ApiDecimal = Field(..., description="本期已使用金額")
    remaining_amount: ApiDecimal = Field(..., description="剩餘額度（可為負數代表超支）")
    is_over_budget: bool = Field(..., description="是否已超支")


class BudgetSummaryRead(AutoSchema):
    """[回傳格式] 預算本期執行摘要"""

    budget: BudgetRead = Field(..., description="預算基本資訊")
    period_start: date = Field(..., description="本期起始日")
    period_end: date = Field(..., description="本期結束日")
    total_limit: ApiDecimal | None = Field(None, description="總預算上限（未設定則為 null）")
    total_spent: ApiDecimal = Field(..., description="本期總支出")
    total_remaining: ApiDecimal | None = Field(None, description="總剩餘額度（未設定上限則為 null）")
    is_over_total: bool = Field(..., description="是否已超過總預算")
    items: list[BudgetItemSummaryRead] = Field(default=[], description="各分類執行明細")
