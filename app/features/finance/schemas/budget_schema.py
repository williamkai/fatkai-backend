from datetime import date, datetime
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from app.features.finance.schemas._decimal_types import FinanceAmount
from app.features.finance.schemas.category_schema import CategoryBriefRead
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import FINANCE_BUDGET_ITEMS_MAX, FinanceBudgetPeriodType
from app.shared.numeric import ApiDecimal
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class BudgetItemCreate(AutoSchema):
    """[子組件] 預算分類明細（建立時提供）"""

    category_id: int = Field(..., description="分類 ID")
    limit_amount: FinanceAmount = Field(..., gt=0, description="該分類的預算上限")


def _reject_duplicate_item_categories(items: list[BudgetItemCreate] | None) -> None:
    """同一預算的分類不可重複。"""
    if items is None:
        return
    category_ids = [item.category_id for item in items]
    if len(category_ids) != len(set(category_ids)):
        raise ValueError("同一預算不可重複設定相同分類")


class BudgetCreate(AutoSchema):
    """[建立請求] 新增預算"""

    name: str = Field(..., min_length=1, max_length=100, description="預算名稱", examples=["生活費預算"])
    period_type: FinanceBudgetPeriodType = Field(
        default=FinanceBudgetPeriodType.MONTHLY,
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
    total_limit_amount: FinanceAmount | None = Field(
        None,
        gt=0,
        description="總預算上限（選填，不設定則只追蹤各分類）",
    )
    is_active: bool = Field(default=True, description="是否啟用此預算")
    items: list[BudgetItemCreate] = Field(
        default_factory=list,
        max_length=FINANCE_BUDGET_ITEMS_MAX,
        description=f"預算分類明細列表；每個 category_id 不可重複（最多 {FINANCE_BUDGET_ITEMS_MAX} 筆）",
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @model_validator(mode="after")
    def validate_billing_start_day_for_period(self) -> BudgetCreate:
        """yearly 模式的 billing_start_day 代表起算月份，必須介於 1~12。"""
        if self.period_type == FinanceBudgetPeriodType.YEARLY and self.billing_start_day > 12:
            raise ValueError("yearly 預算的 billing_start_day 代表起算月份，必須介於 1~12")
        return self

    @model_validator(mode="after")
    def reject_duplicate_item_categories(self) -> BudgetCreate:
        _reject_duplicate_item_categories(self.items)
        return self


class BudgetUpdate(AutoSchema):
    """[更新請求] 修改預算資訊（全選填）。

    傳入 items 時會在驗證通過後全量替換分類明細；省略或 null 代表不異動。
    total_limit_amount 為 null 時清除總上限。
    """

    name: str | None = Field(
        None, min_length=1, max_length=100, description="預算名稱", json_schema_extra=omit_null_in_json_schema
    )
    billing_start_day: int | None = Field(
        None,
        ge=1,
        le=31,
        description="每期起算值（monthly: 1~31；yearly: 1~12）",
        json_schema_extra=omit_null_in_json_schema,
    )
    total_limit_amount: FinanceAmount | None = Field(
        None, gt=0, description="總預算上限（省略 = 不變更；null = 清除上限）"
    )
    is_active: bool | None = Field(None, description="是否啟用", json_schema_extra=omit_null_in_json_schema)
    items: list[BudgetItemCreate] | None = Field(
        None,
        max_length=FINANCE_BUDGET_ITEMS_MAX,
        description=(
            f"分類明細全量替換（省略或 null = 不變更；[] = 清空明細）；"
            f"每個category_id不可重複（最多 {FINANCE_BUDGET_ITEMS_MAX} 筆）"
        ),
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> BudgetUpdate:
        reject_explicit_null_fields(self, ("name", "billing_start_day", "is_active"))
        return self

    @model_validator(mode="after")
    def reject_duplicate_item_categories(self) -> BudgetUpdate:
        _reject_duplicate_item_categories(self.items)
        return self


class BudgetItemRead(AutoSchema):
    """[子組件] 預算分類明細（回傳）"""

    id: int = Field(..., description="明細 ID")
    category_id: int = Field(..., description="分類 ID")
    category: CategoryBriefRead = Field(..., description="分類摘要")
    limit_amount: ApiDecimal = Field(..., description="預算上限")


class BudgetRead(AutoSchema):
    """[回傳格式] 預算詳細資訊"""

    id: int = Field(..., description="預算 ID")
    client_uuid: ClientUuid
    name: str = Field(..., description="預算名稱")
    period_type: str = Field(..., description="預算週期類型")
    billing_start_day: int = Field(..., description="每期起算日")
    total_limit_amount: ApiDecimal | None = Field(None, description="總預算上限")
    is_active: bool = Field(..., description="是否啟用")
    items: list[BudgetItemRead] = Field(default_factory=list, description="分類預算明細")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間，供 PWA 本地鏡像同步游標使用")


class BudgetSyncParams(AutoSchema):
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


class BudgetSyncRead(BudgetRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )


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
    total_spent: ApiDecimal = Field(
        ...,
        description="本期總支出；有分類明細時為各明細支出加總，沒有明細但設有總上限時為該期全部支出",
    )
    total_remaining: ApiDecimal | None = Field(None, description="總剩餘額度（未設定上限則為 null）")
    is_over_total: bool = Field(..., description="是否已超過總預算")
    items: list[BudgetItemSummaryRead] = Field(default_factory=list, description="各分類執行明細")
