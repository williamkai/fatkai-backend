from datetime import datetime
from typing import Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import FinanceCategoryType
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class CategoryCreate(AutoSchema):
    """[建立請求] 新增自訂收支分類"""

    name: str = Field(..., min_length=1, max_length=100, description="分類名稱", examples=["外食"])
    category_type: FinanceCategoryType = Field(
        ...,
        description=f"分類類型 ({', '.join(t.value for t in FinanceCategoryType)})",
        examples=["expense"],
    )
    parent_id: int | None = Field(None, description="父層分類 ID（建立子分類時提供）")
    icon: str | None = Field(None, max_length=100, description="圖示（emoji 或圖示代碼）", examples=["🍜"])
    color: str | None = Field(None, max_length=30, description="顏色（Hex 或代碼）", examples=["#FF5733"])
    sort_order: int = Field(default=0, ge=0, description="排序權重（數字越小越前面）")
    client_uuid: ClientUuid = Field(default_factory=uuid4)


class CategoryUpdate(AutoSchema):
    """[更新請求] 修改自訂分類 (全選填；僅自訂分類可修改)"""

    name: str | None = Field(
        None, min_length=1, max_length=100, description="分類名稱", json_schema_extra=omit_null_in_json_schema
    )
    icon: str | None = Field(None, max_length=100, description="圖示")
    color: str | None = Field(None, max_length=30, description="顏色")
    sort_order: int | None = Field(None, ge=0, description="排序權重", json_schema_extra=omit_null_in_json_schema)

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> CategoryUpdate:
        reject_explicit_null_fields(self, ("name", "sort_order"))
        return self


class CategoryBriefRead(AutoSchema):
    """[子組件] 交易 / 預算回傳時的分類摘要"""

    id: int = Field(..., description="分類 ID")
    name: str = Field(..., description="分類名稱")
    icon: str | None = Field(None, description="圖示")
    color: str | None = Field(None, description="顏色")


class CategoryRead(AutoSchema):
    """[回傳格式] 收支分類詳細資訊"""

    id: int = Field(..., description="分類 ID")
    client_uuid: ClientUuid
    name: str = Field(..., description="分類名稱")
    category_type: str = Field(..., description="分類類型 (income/expense)")
    icon: str | None = Field(None, description="圖示")
    color: str | None = Field(None, description="顏色")
    sort_order: int = Field(..., description="排序權重")
    is_system: bool = Field(..., description="是否為系統預設分類（系統分類不可修改/刪除）")
    parent_id: int | None = Field(None, description="父層分類 ID")
    parent: CategoryBriefRead | None = Field(None, description="父層分類摘要")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間，供 PWA 本地鏡像同步游標使用")


class CategorySyncParams(AutoSchema):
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


class CategorySyncRead(CategoryRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )
