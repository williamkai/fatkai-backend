from datetime import datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from app.features.finance.schemas._decimal_types import FinanceAmount
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import FinanceAccountNature, FinanceAccountType
from app.shared.numeric import ApiDecimal
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor

AccountCurrencyValue = Literal["TWD"]


class CreditCardSettingsCreate(AutoSchema):
    """[子組件] 信用卡帳戶專屬設定（建立 / 更新時可選填）"""

    credit_limit: FinanceAmount | None = Field(None, ge=0, description="信用額度")
    billing_day: int | None = Field(None, ge=1, le=31, description="每月結帳日 (1~31)")
    payment_due_day: int | None = Field(None, ge=1, le=31, description="每月繳款截止日 (1~31)")
    default_payment_account_id: int | None = Field(None, description="預設繳款帳戶 ID")


class CreditCardSettingsRead(AutoSchema):
    """[子組件] 信用卡帳戶專屬設定（回傳）"""

    id: int = Field(..., description="設定 ID")
    credit_limit: ApiDecimal | None = Field(None, description="信用額度")
    billing_day: int | None = Field(None, description="每月結帳日")
    payment_due_day: int | None = Field(None, description="每月繳款截止日")
    default_payment_account_id: int | None = Field(None, description="預設繳款帳戶 ID")


class AccountCreate(AutoSchema):
    """[建立請求] 新增記帳帳戶"""

    name: str = Field(..., min_length=1, max_length=100, description="帳戶名稱", examples=["玉山活儲"])
    account_type: FinanceAccountType = Field(
        ...,
        description=f"帳戶類型 ({', '.join(t.value for t in FinanceAccountType)})",
        examples=["bank"],
    )
    account_nature: FinanceAccountNature = Field(
        default=FinanceAccountNature.ASSET,
        description=f"帳戶性質 ({', '.join(n.value for n in FinanceAccountNature)})",
        examples=["asset"],
    )
    currency: AccountCurrencyValue = Field(
        default="TWD",
        description="幣別；v1 僅支援 TWD，多幣別與匯率為未來功能",
        examples=["TWD"],
    )
    initial_balance: FinanceAmount = Field(
        default=Decimal("0.00"),
        ge=0,
        description="初始餘額（資產帳戶為期初餘額；信用卡／貸款為期初欠款，正數）",
    )
    note: str | None = Field(None, max_length=500, description="備註")
    parent_id: int | None = Field(None, description="父層帳戶 ID（建立子帳戶時提供）")
    credit_card_settings: CreditCardSettingsCreate | None = Field(
        None, description="信用卡設定（account_type=credit_card 時可提供）"
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @model_validator(mode="after")
    def validate_child_account(self) -> AccountCreate:
        """子帳建立：initial_balance 須為 0，撥款請另呼叫 transfer API。"""
        if self.parent_id is not None and self.initial_balance != Decimal("0"):
            raise ValueError("子帳戶 initial_balance 須為 0，撥款請建立 transfer 交易")
        return self

    @model_validator(mode="after")
    def validate_credit_card_settings_only_for_credit_card(self) -> AccountCreate:
        """非信用卡不得附帶 credit_card_settings（契約：僅 credit_card 可有設定）。"""
        if self.credit_card_settings is not None and self.account_type != FinanceAccountType.CREDIT_CARD:
            raise ValueError("僅信用卡帳戶可提供 credit_card_settings")
        return self


class AccountUpdate(AutoSchema):
    """[更新請求] 修改帳戶資訊 (全選填)"""

    name: str | None = Field(
        None, min_length=1, max_length=100, description="帳戶名稱", json_schema_extra=omit_null_in_json_schema
    )
    note: str | None = Field(None, max_length=500, description="備註")
    credit_card_settings: CreditCardSettingsCreate | None = Field(
        None,
        description=(
            "信用卡設定（傳 null 清除整組設定；傳物件則只更新有提供的欄位，"
            "未提供者維持原值，欄位明確傳 null 則清除該欄位）"
        ),
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> AccountUpdate:
        reject_explicit_null_fields(self, ("name",))
        return self


class AccountClose(AutoSchema):
    """[封存請求] 封存帳戶；頂層可選轉入後再封，子帳餘額自動回母。"""

    transfer_to_account_id: int | None = Field(
        default=None,
        description=(
            "選填；僅頂層封存且餘額 > 0 時使用。"
            "資產帳戶：餘額轉出至目標帳戶後封存；"
            "負債帳戶：僅能合併至其他負債帳戶。"
            "子帳會自動回母，可不傳。"
        ),
    )


class AccountPartition(AutoSchema):
    """[分割請求] 在父帳下原子建立子帳，可選從父帳撥款。"""

    name: str = Field(..., min_length=1, max_length=100, description="子帳名稱", examples=["旅遊基金"])
    note: str | None = Field(None, max_length=500, description="備註")
    allocate_amount: FinanceAmount | None = Field(
        default=None,
        ge=0,
        description="選填；> 0 時於同一交易內從父帳 transfer 至新子帳",
    )


class AccountBriefRead(AutoSchema):
    """[子組件] 交易 / 儀表板回傳時的帳戶摘要"""

    id: int = Field(..., description="帳戶 ID")
    name: str = Field(..., description="帳戶名稱")
    account_type: str = Field(..., description="帳戶類型")
    currency: str = Field(..., description="幣別")


class AccountRead(AutoSchema):
    """[回傳格式] 記帳帳戶詳細資訊"""

    id: int = Field(..., description="帳戶 ID")
    client_uuid: ClientUuid
    name: str = Field(..., description="帳戶名稱")
    account_type: str = Field(..., description="帳戶類型")
    account_nature: str = Field(..., description="帳戶性質")
    currency: str = Field(..., description="幣別")
    initial_balance: ApiDecimal = Field(..., description="初始餘額")
    current_balance: ApiDecimal = Field(..., description="目前餘額（由交易自動維護）")
    note: str | None = Field(None, description="備註")
    credit_card_settings: CreditCardSettingsRead | None = Field(None, description="信用卡設定（非信用卡帳戶為 null）")
    parent_id: int | None = Field(None, description="父層帳戶 ID（子帳戶才有值）")
    is_leaf: bool = Field(
        default=True,
        description="是否無子帳（UI 用）；有子帳的父帳為 false",
    )
    is_bookable: bool = Field(
        default=True,
        description="是否可記帳／轉帳（父帳與子帳皆可）。目標綁定須 is_leaf=true 的葉子帳戶。",
    )
    children_balance_sum: ApiDecimal = Field(
        default=Decimal("0.00"),
        description="直接子帳戶餘額加總",
    )
    family_balance: ApiDecimal = Field(
        default=Decimal("0.00"),
        description="本戶總額 = current_balance + children_balance_sum",
    )
    children: list[AccountBriefRead] = Field(default_factory=list, description="直接子帳戶列表")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間，供 PWA 本地鏡像同步游標使用")


class AccountSyncParams(AutoSchema):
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


class AccountSyncRead(AccountRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None,
        description=(
            "封存時間 (UTC)；非 None 代表帳戶已封存，裝置應保留本地列並標記為封存（維持歷史交易關聯），不可實體移除"
        ),
    )
