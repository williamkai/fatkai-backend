from datetime import date, datetime
from typing import Literal
from uuid import uuid4

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.features.finance.schemas.account_schema import AccountBriefRead
from app.features.finance.schemas.category_schema import CategoryBriefRead
from app.shared.base_schema import AutoSchema
from app.shared.constants import FinanceTransactionType
from app.shared.numeric import ApiDecimal
from app.shared.types import ClientUuid

TransactionTypeValue = Literal["income", "expense", "transfer", "adjustment_add", "adjustment_sub"]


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
    transaction_type: TransactionTypeValue = Field(
        ...,
        description=f"交易類型 ({', '.join(t.value for t in FinanceTransactionType)})",
        examples=["expense"],
    )
    amount: ApiDecimal = Field(..., gt=0, description="交易金額（必須大於 0）", examples=[350.00])
    transaction_at: datetime = Field(..., description="交易時間")
    merchant: str | None = Field(None, max_length=300, description="商家或交易對象", examples=["全家便利商店"])
    description: str | None = Field(None, max_length=1000, description="交易描述")
    note: str | None = Field(None, description="備註")
    transfer_account_id: int | None = Field(
        None, description="轉帳目標帳戶 ID（transaction_type=transfer 時必填，不可與 account_id 相同）"
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @field_validator("transaction_type")
    @classmethod
    def validate_transaction_type(cls, v: str) -> str:
        valid = {t.value for t in FinanceTransactionType}
        if v not in valid:
            msg = f"transaction_type 必須為 {', '.join(sorted(valid))} 之一"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def normalize_fields_by_transaction_type(self) -> TransactionCreate:
        """依交易類型正規化欄位：僅 transfer 允許 transfer_account_id（H-07）。"""
        tx_type = self.transaction_type
        transfer = FinanceTransactionType.TRANSFER.value
        income = FinanceTransactionType.INCOME.value
        expense = FinanceTransactionType.EXPENSE.value

        if tx_type == transfer:
            if self.transfer_account_id is None:
                raise ValueError("transfer 類型必須指定 transfer_account_id")
            if self.transfer_account_id == self.account_id:
                raise ValueError("轉帳來源與目標帳戶不可相同")
            self.category_id = None
            return self

        self.transfer_account_id = None

        if tx_type in (income, expense) and self.category_id is None:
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

    amount: ApiDecimal | None = Field(None, gt=0, description="交易金額")
    transaction_at: datetime | None = Field(None, description="交易時間")
    merchant: str | None = Field(None, max_length=300, description="商家或交易對象")
    description: str | None = Field(None, max_length=1000, description="交易描述")
    note: str | None = Field(None, description="備註")
    category_id: int | None = Field(None, description="收支分類 ID（不可設為 null 解除綁定；省略則不變更）")

    @model_validator(mode="after")
    def reject_explicit_null_category(self) -> TransactionUpdate:
        if "category_id" in self.model_fields_set and self.category_id is None:
            raise ValueError("category_id 不可設為 null")
        return self


class TransactionListParams(AutoSchema):
    """[搜尋參數封裝] 交易列表篩選"""

    account_id: int | None = Field(None, description="依帳戶篩選")
    category_id: int | None = Field(None, description="依分類篩選")
    transaction_type: TransactionTypeValue | None = Field(None, description="依交易類型篩選")
    start_date: date | None = Field(None, description="開始日期（含，格式 YYYY-MM-DD）")
    end_date: date | None = Field(None, description="結束日期（含，格式 YYYY-MM-DD）")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class TransactionRead(AutoSchema):
    """[回傳格式] 交易記錄詳細資訊"""

    id: int = Field(..., description="交易 ID")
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
    updated_at: datetime = Field(..., description="最後更新時間")
