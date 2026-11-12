from datetime import datetime
from typing import Annotated

from pydantic import Field, model_validator

from app.features.shop.constants import (
    PRODUCT_DESCRIPTION_MAX_LENGTH,
    PRODUCT_MAX_IMAGES,
    PRODUCT_MAX_VARIANTS,
    PRODUCT_NAME_MAX_LENGTH,
    PRODUCT_VARIANT_LOOKUP_MAX_IDS,
    PRODUCT_VARIANT_MAX_PRICE,
    PRODUCT_VARIANT_MIN_PRICE,
    PRODUCT_VARIANT_NAME_MAX_LENGTH,
)
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.schema_validators import reject_explicit_null_fields


class ProductVariantWrite(AutoSchema):
    """[Admin 寫入] 商品規格；在清單中的位置即顯示順序"""

    id: int | None = Field(default=None, ge=1, description="既有規格 ID；省略代表新增（建立商品時不可帶）")
    name: str = Field(
        ..., min_length=1, max_length=PRODUCT_VARIANT_NAME_MAX_LENGTH, description="規格名稱", examples=["藍色"]
    )
    price: int = Field(
        ..., ge=PRODUCT_VARIANT_MIN_PRICE, le=PRODUCT_VARIANT_MAX_PRICE, description="價格（新台幣整數元）"
    )
    is_listed: bool = Field(default=True, description="是否上架")


def _ensure_valid_variants(variants: list[ProductVariantWrite]) -> None:
    """同一商品內規格名稱（不分大小寫）與既有規格 ID 都不可重複。"""
    names = [variant.name.lower() for variant in variants]
    if len(set(names)) != len(names):
        raise ValueError("規格名稱不可重複")
    ids = [variant.id for variant in variants if variant.id is not None]
    if len(set(ids)) != len(ids):
        raise ValueError("規格 ID 不可重複")


def _ensure_unique_image_ids(image_file_ids: list[int]) -> None:
    if len(set(image_file_ids)) != len(image_file_ids):
        raise ValueError("同一商品不可重複使用同一張圖片")


class ProductCreate(AutoSchema):
    """[Admin 建立請求] 新增商品，連同規格與圖片一次送出"""

    category_id: int = Field(..., ge=1, description="商品分類 ID（須為啟用中的分類）")
    name: str = Field(
        ..., min_length=1, max_length=PRODUCT_NAME_MAX_LENGTH, description="商品名稱", examples=["棒球帽"]
    )
    description: str = Field(default="", max_length=PRODUCT_DESCRIPTION_MAX_LENGTH, description="商品描述（純文字）")
    is_listed: bool = Field(default=False, description="是否上架")
    variants: list[ProductVariantWrite] = Field(
        ..., min_length=1, max_length=PRODUCT_MAX_VARIANTS, description="規格清單（至少一筆），順序即顯示順序"
    )
    image_file_ids: list[int] = Field(
        default_factory=list, max_length=PRODUCT_MAX_IMAGES, description="圖片的檔案 ID，順序即顯示順序，第一張為封面"
    )

    @model_validator(mode="after")
    def validate_nested_lists(self) -> ProductCreate:
        if any(variant.id is not None for variant in self.variants):
            raise ValueError("建立商品時規格不可帶 id")
        _ensure_valid_variants(self.variants)
        _ensure_unique_image_ids(self.image_file_ids)
        return self


class ProductUpdate(AutoSchema):
    """[Admin 更新請求] 修改商品（全選填）；有送 variants／image_file_ids 時以送來的清單為準整批同步"""

    category_id: int | None = Field(
        default=None, ge=1, description="商品分類 ID", json_schema_extra=omit_null_in_json_schema
    )
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=PRODUCT_NAME_MAX_LENGTH,
        description="商品名稱",
        json_schema_extra=omit_null_in_json_schema,
    )
    description: str | None = Field(
        default=None,
        max_length=PRODUCT_DESCRIPTION_MAX_LENGTH,
        description="商品描述（純文字）",
        json_schema_extra=omit_null_in_json_schema,
    )
    is_listed: bool | None = Field(default=None, description="是否上架", json_schema_extra=omit_null_in_json_schema)
    variants: list[ProductVariantWrite] | None = Field(
        default=None,
        min_length=1,
        max_length=PRODUCT_MAX_VARIANTS,
        description="完整規格清單：帶 id 者更新、不帶 id 者新增、未出現的既有規格會被刪除",
        json_schema_extra=omit_null_in_json_schema,
    )
    image_file_ids: list[int] | None = Field(
        default=None,
        max_length=PRODUCT_MAX_IMAGES,
        description="完整圖片清單（檔案 ID），整批取代既有圖片；空陣列代表移除全部",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def validate_fields(self) -> ProductUpdate:
        reject_explicit_null_fields(
            self, ("category_id", "name", "description", "is_listed", "variants", "image_file_ids")
        )
        if self.variants is not None:
            _ensure_valid_variants(self.variants)
        if self.image_file_ids is not None:
            _ensure_unique_image_ids(self.image_file_ids)
        return self


class ProductAdminSearchParams(AutoSchema):
    """[Admin 查詢參數] 商品列表"""

    category_id: int | None = Field(default=None, ge=1, description="依分類篩選")
    is_listed: bool | None = Field(default=None, description="依上架狀態篩選")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class ProductPublicSearchParams(AutoSchema):
    """[公開查詢參數] 商品列表（免登入）"""

    category_id: int | None = Field(default=None, ge=1, description="依分類篩選")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class ProductVariantRead(AutoSchema):
    """[回傳格式] 商品規格"""

    id: int = Field(..., description="規格 ID")
    name: str = Field(..., description="規格名稱")
    price: int = Field(..., description="價格（新台幣整數元）")
    is_listed: bool = Field(..., description="是否上架")
    sort_order: int = Field(..., description="顯示排序")


class ProductImageRead(AutoSchema):
    """[回傳格式] 商品圖片"""

    file_id: int = Field(..., description="檔案 ID")
    url: str = Field(..., description="圖片公開網址")
    sort_order: int = Field(..., description="顯示排序（最小者為封面）")


class ProductAdminRead(AutoSchema):
    """[Admin 回傳格式] 商品完整資料，含全部未刪除的規格與圖片"""

    id: int = Field(..., description="商品 ID")
    category_id: int = Field(..., description="商品分類 ID")
    category_name: str = Field(..., description="商品分類名稱")
    name: str = Field(..., description="商品名稱")
    description: str = Field(..., description="商品描述")
    is_listed: bool = Field(..., description="是否上架")
    variants: list[ProductVariantRead] = Field(..., description="規格清單（含未上架）")
    images: list[ProductImageRead] = Field(..., description="圖片清單")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class ProductPublicListRead(AutoSchema):
    """[公開回傳格式] 商品列表項目"""

    id: int = Field(..., description="商品 ID")
    category_id: int = Field(..., description="商品分類 ID")
    category_name: str = Field(..., description="商品分類名稱")
    name: str = Field(..., description="商品名稱")
    description: str = Field(..., description="商品描述（純文字）")
    variants: list[ProductVariantRead] = Field(..., description="上架且未刪除的規格清單，依顯示順序排列")
    cover_image_url: str | None = Field(None, description="封面圖片網址；沒有圖片時為 null")
    min_price: int = Field(..., description="上架中規格的最低價格（新台幣整數元）")
    has_multiple_prices: bool = Field(..., description="上架中規格是否有不同價格（前台可顯示「起」）")


class ProductVariantLookupParams(AutoSchema):
    """[公開查詢參數] Cart 顯示所需的規格 ID 集合"""

    variant_ids: list[Annotated[int, Field(ge=1)]] = Field(
        ...,
        min_length=1,
        max_length=PRODUCT_VARIANT_LOOKUP_MAX_IDS,
        description=f"規格 ID 清單，1 至 {PRODUCT_VARIANT_LOOKUP_MAX_IDS} 筆；使用重複的 variant_ids 查詢參數",
    )


class ProductVariantCartRead(AutoSchema):
    """[公開回傳格式] Cart 的規格現況；已無法購買的既存規格仍可供顯示"""

    id: int = Field(..., description="規格 ID")
    name: str = Field(..., description="規格目前的名稱")
    price: int = Field(..., description="目前價格（新台幣整數元）")
    product_id: int = Field(..., description="商品 ID")
    product_name: str = Field(..., description="商品目前的名稱")
    cover_image_url: str | None = Field(None, description="封面圖片網址；沒有圖片時為 null")
    is_purchasable: bool = Field(..., description="商品與規格皆未刪除且已上架，且商品分類啟用中時為 true")


class ProductPublicRead(AutoSchema):
    """[公開回傳格式] 商品頁，只含上架中的規格"""

    id: int = Field(..., description="商品 ID")
    category_id: int = Field(..., description="商品分類 ID")
    category_name: str = Field(..., description="商品分類名稱")
    name: str = Field(..., description="商品名稱")
    description: str = Field(..., description="商品描述")
    variants: list[ProductVariantRead] = Field(..., description="上架中的規格清單")
    images: list[ProductImageRead] = Field(..., description="圖片清單")
