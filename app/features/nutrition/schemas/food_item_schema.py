from datetime import datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from app.features.nutrition.constants import FOOD_DESCRIPTION_MAX_LENGTH
from app.features.nutrition.labels import build_source_label
from app.features.nutrition.schemas._decimal_types import (
    CaloriesApiDecimal,
    MacroApiDecimal,
    RequiredCaloriesApiDecimal,
    RequiredMacroApiDecimal,
    ServingApiDecimal,
    SodiumApiDecimal,
)
from app.features.nutrition.schemas.food_vendor_schema import FoodVendorBrief
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import Allergen, SearchScope, VendorChannel
from app.shared.numeric import ApiDecimal
from app.shared.schema_validators import reject_explicit_null_fields
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


def _dedupe_allergens(value: list[Allergen] | None) -> list[Allergen] | None:
    """過敏原保留首次出現順序並去除重複。"""
    return None if value is None else list(dict.fromkeys(value))


def _validate_vendor_ids(value: list[int] | None) -> list[int] | None:
    """廠商 ID 必須為正整數，保留首次出現順序並去除重複。"""
    if value is None:
        return None
    if any(vendor_id < 1 for vendor_id in value):
        raise ValueError("vendor_ids 必須為正整數")
    return list(dict.fromkeys(value))


class FoodSearchParams(AutoSchema):
    """[搜尋參數封裝] 食物資料庫搜尋"""

    keyword: str | None = Field(
        default=None,
        max_length=100,
        description="搜尋食物名稱與品牌；排序為最近更新（預設）時，名稱完全符合 > 開頭符合 > 包含 > 僅品牌符合 優先",
    )
    scope: SearchScope = Field(
        default=SearchScope.ALL,
        description=(
            "搜尋範圍策略（預設 all）：all=所有 Public 加上自己的 Private、"
            "mine=自己的 Private 加上自己建立且尚未被自己 Fork 的 Public、"
            "smart=自己的 Private 加上尚未被自己 Fork 的 Public、"
            "public=僅所有 Public（含自己建立的）、"
            "unused_public=尚未被自己 Fork 且自己的飲食紀錄從未引用的 Public"
        ),
    )
    vendor_id: int | None = Field(default=None, ge=1, description="只看在此廠商買得到的食物")
    channel: VendorChannel | None = Field(default=None, description="只看在此通路類型（如超商）買得到的食物")
    category_id: int | None = Field(default=None, ge=1, description="只看此食物分類")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    sort_by: Literal["updated_at", "created_at", "calories", "protein", "fat", "carbohydrates"] = Field(
        default="updated_at", description="排序基準欄位"
    )
    order: Literal["asc", "desc"] = Field(default="desc", description="排序方向")
    mine_first: bool = Field(
        default=True,
        description=(
            "是否優先顯示自己的項目（預設 true）：smart 僅優先自己的 Private；"
            "all／mine 優先自己建立的項目；false 為混合排序；public／unused_public 範圍無效"
        ),
    )


class FoodSyncParams(AutoSchema):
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


class AdminFoodSearchParams(AutoSchema):
    """[Admin 搜尋參數] 查詢全部 Public 與 Private FoodItem。"""

    keyword: str | None = Field(
        default=None,
        min_length=0,
        max_length=100,
        description="搜尋食物名稱與品牌",
    )
    is_public: bool | None = Field(default=None, description="公開狀態；未提供時查詢全部")
    creator_id: int | None = Field(default=None, ge=1, description="建立者 User ID")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    sort_by: Literal["name", "updated_at", "created_at", "calories", "protein", "fat", "carbohydrates"] = Field(
        default="updated_at", description="排序基準欄位"
    )
    order: Literal["asc", "desc"] = Field(default="desc", description="排序方向")


class FoodCreate(AutoSchema):
    """[建立請求] 新增食物資料"""

    name: str = Field(..., min_length=1, max_length=100, description="食物名稱", examples=["大燕麥片"])
    brand: str | None = Field(None, max_length=50, description="商品品牌（不是販售通路）", examples=["桂格"])
    vendor_ids: list[int] | None = Field(
        None, max_length=10, description="在哪些廠商買得到（需為啟用中的廠商；未提供代表不指定）"
    )
    category_id: int | None = Field(None, ge=1, description="食物分類 ID（需為啟用中的分類）")
    description: str | None = Field(None, max_length=FOOD_DESCRIPTION_MAX_LENGTH, description="食物描述或備註")
    serving_amount: ServingApiDecimal = Field(
        Decimal("1.00"), gt=0, description="每份數量（超過 2 位小數時四捨五入）", examples=[100.00]
    )
    serving_unit: str = Field("g", max_length=20, description="單位", examples=["g"])
    total_servings: ServingApiDecimal = Field(
        Decimal("1.00"), gt=0, description="包裝總份數（超過 2 位小數時四捨五入）", examples=[1.00]
    )
    calories: RequiredCaloriesApiDecimal = Field(..., ge=0, description="熱量 (kcal)", examples=[378.0])
    protein: RequiredMacroApiDecimal = Field(..., ge=0, description="蛋白質 (g)", examples=[13.00])
    fat: RequiredMacroApiDecimal = Field(..., ge=0, description="脂肪總量 (g)", examples=[8.00])
    carbohydrates: RequiredMacroApiDecimal = Field(..., ge=0, description="碳水總量 (g)", examples=[67.00])
    sodium: SodiumApiDecimal | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: MacroApiDecimal | None = Field(None, ge=0, description="糖 (g)")
    fiber: MacroApiDecimal | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: MacroApiDecimal | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: MacroApiDecimal | None = Field(None, ge=0, description="反式脂肪 (g)")
    caffeine: MacroApiDecimal | None = Field(None, ge=0, description="咖啡因 (mg)")
    allergens: list[Allergen] | None = Field(
        None, max_length=len(Allergen), description="過敏原代碼；未提供代表未知，空陣列代表已確認無"
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @field_validator("allergens")
    @classmethod
    def dedupe_allergens(cls, value: list[Allergen] | None) -> list[Allergen] | None:
        return _dedupe_allergens(value)

    @field_validator("vendor_ids")
    @classmethod
    def validate_vendor_ids(cls, value: list[int] | None) -> list[int] | None:
        return _validate_vendor_ids(value)


class FoodUpdate(AutoSchema):
    """[更新請求] 修改食物資料 (全選填)"""

    name: str | None = Field(
        None, min_length=1, max_length=100, description="食物名稱", json_schema_extra=omit_null_in_json_schema
    )
    brand: str | None = Field(None, max_length=50, description="商品品牌（不是販售通路）")
    vendor_ids: list[int] | None = Field(
        None,
        max_length=10,
        description="在哪些廠商買得到，整組取代；空陣列代表清除",
        json_schema_extra=omit_null_in_json_schema,
    )
    category_id: int | None = Field(None, ge=1, description="食物分類 ID；明確傳 null 代表清除")
    description: str | None = Field(None, max_length=FOOD_DESCRIPTION_MAX_LENGTH, description="食物描述或備註")
    serving_amount: ServingApiDecimal | None = Field(
        None, gt=0, description="每份數量（超過 2 位小數時四捨五入）", json_schema_extra=omit_null_in_json_schema
    )
    serving_unit: str | None = Field(
        None, max_length=20, description="單位", json_schema_extra=omit_null_in_json_schema
    )
    total_servings: ServingApiDecimal | None = Field(
        None, gt=0, description="包裝總份數（超過 2 位小數時四捨五入）", json_schema_extra=omit_null_in_json_schema
    )
    calories: CaloriesApiDecimal | None = Field(
        None, ge=0, description="熱量 (kcal)", json_schema_extra=omit_null_in_json_schema
    )
    protein: MacroApiDecimal | None = Field(
        None, ge=0, description="蛋白質 (g)", json_schema_extra=omit_null_in_json_schema
    )
    fat: MacroApiDecimal | None = Field(
        None, ge=0, description="脂肪總量 (g)", json_schema_extra=omit_null_in_json_schema
    )
    carbohydrates: MacroApiDecimal | None = Field(
        None, ge=0, description="碳水總量 (g)", json_schema_extra=omit_null_in_json_schema
    )
    sodium: SodiumApiDecimal | None = Field(None, ge=0, description="鈉 (mg)")
    sugar: MacroApiDecimal | None = Field(None, ge=0, description="糖 (g)")
    fiber: MacroApiDecimal | None = Field(None, ge=0, description="膳食纖維 (g)")
    saturated_fat: MacroApiDecimal | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: MacroApiDecimal | None = Field(None, ge=0, description="反式脂肪 (g)")
    caffeine: MacroApiDecimal | None = Field(None, ge=0, description="咖啡因 (mg)")
    allergens: list[Allergen] | None = Field(
        None, max_length=len(Allergen), description="過敏原代碼；null 代表改回未知，空陣列代表已確認無"
    )

    @field_validator("allergens")
    @classmethod
    def dedupe_allergens(cls, value: list[Allergen] | None) -> list[Allergen] | None:
        return _dedupe_allergens(value)

    @field_validator("vendor_ids")
    @classmethod
    def validate_vendor_ids(cls, value: list[int] | None) -> list[int] | None:
        return _validate_vendor_ids(value)

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> FoodUpdate:
        reject_explicit_null_fields(
            self,
            (
                "name",
                "serving_amount",
                "serving_unit",
                "total_servings",
                "calories",
                "protein",
                "fat",
                "carbohydrates",
                "vendor_ids",
            ),
        )
        return self


class FoodRead(AutoSchema):
    """[回傳格式] 食物資料與營養素"""

    id: int = Field(..., description="系統食物 ID")
    name: str = Field(..., description="食物名稱")
    brand: str | None = Field(None, description="商品品牌（不是販售通路）")
    vendors: list[FoodVendorBrief] = Field(default_factory=list, description="在哪些廠商買得到")
    category_id: int | None = Field(None, description="食物分類 ID")
    category_name: str | None = Field(None, description="食物分類名稱")
    manufacturer: str | None = Field(None, description="製造商名稱")
    description: str | None = Field(None, description="食物描述或備註")
    serving_amount: ApiDecimal = Field(..., description="每份數量")
    serving_unit: str = Field(..., description="單位")
    total_servings: ApiDecimal = Field(..., description="本包裝含幾份")
    calories: ApiDecimal = Field(..., description="熱量 (kcal)")
    protein: ApiDecimal = Field(..., description="蛋白質 (g)")
    fat: ApiDecimal = Field(..., description="脂肪總量 (g)")
    carbohydrates: ApiDecimal = Field(..., description="碳水總量 (g)")
    saturated_fat: ApiDecimal | None = Field(None, description="飽和脂肪 (g)")
    trans_fat: ApiDecimal | None = Field(None, description="反式脂肪 (g)")
    sugar: ApiDecimal | None = Field(None, description="糖 (g)")
    fiber: ApiDecimal | None = Field(None, description="膳食纖維 (g)")
    sodium: ApiDecimal | None = Field(None, description="鈉 (mg)")
    caffeine: ApiDecimal | None = Field(None, description="咖啡因 (mg)")
    allergens: list[Allergen] | None = Field(
        None, description="過敏原代碼；null=未知（不可視為安全），空陣列=來源標示無過敏原"
    )
    is_public: bool = Field(..., description="是否公開至全域食物庫")
    creator_id: int | None = Field(None, description="建立者 ID")
    parent_id: int | None = Field(None, description="來源食物 ID (Fork 而來)")
    image_url: str | None = Field(None, description="代表圖片網址")
    client_uuid: ClientUuid
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")

    @computed_field
    def display_title(self) -> str:
        brand_str = f"{self.brand} " if self.brand else ""
        return f"{brand_str}{self.name}"

    @computed_field
    def source_label(self) -> str | None:
        """統一的來源顯示文字（廠商與品牌）。"""
        return build_source_label([vendor.name for vendor in self.vendors], self.brand)


class FoodSyncRead(FoodRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )


class FoodImageSyncResult(AutoSchema):
    """Public FoodItem 代表圖片同步結果。"""

    updated_count: int = Field(..., ge=0, description="本次補上代表圖片（檔案或外部網址）的 Private Fork 數量")


class FoodImageBulkSyncResult(AutoSchema):
    """全部 Public FoodItem 代表圖片批量同步結果。"""

    dry_run: bool = Field(..., description="是否僅預覽；true 時未寫入任何資料")
    file_image_count: int = Field(..., ge=0, description="缺自有圖片、可補上的 Private Fork 數量")
    external_image_count: int = Field(..., ge=0, description="缺外部圖片網址、可補上的 Private Fork 數量")
    updated_count: int = Field(..., ge=0, description="本次（或預覽時將會）被更新的 Private Fork 數量")
