from datetime import date, datetime
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, ConfigDict, Field, model_validator

from app.features.finance.schemas._decimal_types import FinanceAmount
from app.features.finance.schemas.account_schema import AccountBriefRead
from app.features.finance.schemas.category_schema import CategoryBriefRead
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import FinanceTransactionType
from app.shared.date_range import validate_date_range_order
from app.shared.numeric import ApiDecimal
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class TransactionCreate(AutoSchema):
    """[建立請求] 新增一筆交易記錄"""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    account_id: int = Field(..., description="主要影響帳戶 ID")
    category_id: int | None = Field(
        None, description="收支分類 ID（income/expense 必填；transfer/adjustment_add/adjustment_sub 可為 null）"
    )
    transaction_type: FinanceTransactionType = Field(
        ...,
        description=f"交易類型 ({', '.join(t.value for t in FinanceTransactionType)})",
        examples=["expense"],
    )
    amount: FinanceAmount = Field(..., gt=0, description="交易金額（必須大於 0）", examples=[350.00])
    transaction_at: AwareDatetime = Field(..., description="交易時間，須含時區")
    merchant: str | None = Field(None, max_length=300, description="商家或交易對象", examples=["全家便利商店"])
    description: str | None = Field(None, max_length=1000, description="交易描述")
    note: str | None = Field(None, max_length=1000, description="備註")
    transfer_account_id: int | None = Field(
        None, description="轉帳目標帳戶 ID（transaction_type=transfer 時必填，不可與 account_id 相同）"
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @model_validator(mode="after")
    def normalize_fields_by_transaction_type(self) -> TransactionCreate:
        """依交易類型正規化欄位：僅 transfer 允許 transfer_account_id。"""
        tx_type = self.transaction_type

        if tx_type == FinanceTransactionType.TRANSFER:
            if self.transfer_account_id is None:
                raise ValueError("transfer 類型必須指定 transfer_account_id")
            if self.transfer_account_id == self.account_id:
                raise ValueError("轉帳來源與目標帳戶不可相同")
            self.category_id = None
            return self

        self.transfer_account_id = None

        if tx_type in (FinanceTransactionType.INCOME, FinanceTransactionType.EXPENSE) and self.category_id is None:
            raise ValueError(f"{tx_type} 類型必須指定 category_id")

        return self


class TransactionUpdate(AutoSchema):
    """[更新請求] 修改交易記錄 (全選填)

    注意：account_id / transfer_account_id / transaction_type 不可修改。
    如需更換帳戶或類型，請刪除後重新建立。
    """

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    amount: FinanceAmount | None = Field(None, gt=0, description="交易金額", json_schema_extra=omit_null_in_json_schema)
    transaction_at: AwareDatetime | None = Field(
        None, description="交易時間，須含時區", json_schema_extra=omit_null_in_json_schema
    )
    merchant: str | None = Field(None, max_length=300, description="商家或交易對象")
    description: str | None = Field(None, max_length=1000, description="交易描述")
    note: str | None = Field(None, max_length=1000, description="備註")
    category_id: int | None = Field(
        None,
        description="收支分類 ID（不可設為 null 解除綁定；省略則不變更）",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> TransactionUpdate:
        reject_explicit_null_fields(self, ("amount", "transaction_at", "category_id"))
        return self


class TransactionListParams(AutoSchema):
    """[搜尋參數封裝] 交易列表篩選"""

    account_id: int | None = Field(None, description="依帳戶篩選")
    category_id: int | None = Field(None, description="依分類篩選；預設父分類包含其子分類的交易")
    include_child_categories: bool = Field(
        True, description="category_id 為父分類時是否包含子分類的交易；false 代表只看掛在該分類本身的交易"
    )
    transaction_type: FinanceTransactionType | None = Field(None, description="依交易類型篩選")
    start_date: date | None = Field(None, description="開始日期（含，格式 YYYY-MM-DD）")
    end_date: date | None = Field(None, description="結束日期（含，格式 YYYY-MM-DD）")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")

    @model_validator(mode="after")
    def validate_date_range(self) -> TransactionListParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class TransactionRead(AutoSchema):
    """[回傳格式] 交易記錄詳細資訊"""

    id: int = Field(..., description="交易 ID")
    client_uuid: ClientUuid
    account_id: int = Field(..., description="主要影響帳戶 ID")
    account: AccountBriefRead = Field(..., description="帳戶摘要")
    category_id: int | None = Field(None, description="分類 ID")
    category: CategoryBriefRead | None = Field(None, description="分類摘要")
    transaction_type: str = Field(..., description="交易類型")
    amount: ApiDecimal = Field(..., description="交易金額")
    transaction_at: datetime = Field(..., description="交易時間")
    merchant: str | None = Field(None, description="商家或交易對象")
    description: str | None = Field(None, description="交易描述")
    note: str | None = Field(None, description="備註")
    transfer_account_id: int | None = Field(None, description="轉帳目標帳戶 ID")
    transfer_account: AccountBriefRead | None = Field(None, description="轉帳目標帳戶摘要")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間，供 PWA 本地鏡像同步游標使用")


class TransactionSyncParams(AutoSchema):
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


class TransactionSyncRead(TransactionRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )
