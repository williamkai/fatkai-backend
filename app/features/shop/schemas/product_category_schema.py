from pydantic import Field, model_validator

from app.features.shop.constants import PRODUCT_CATEGORY_NAME_MAX_LENGTH
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.schema_validators import reject_explicit_null_fields


class ProductCategoryCreate(AutoSchema):
    """[Admin 建立請求] 新增商品分類"""

    name: str = Field(
        ..., min_length=1, max_length=PRODUCT_CATEGORY_NAME_MAX_LENGTH, description="分類名稱", examples=["冷凍食品"]
    )
    sort_order: int = Field(default=0, ge=0, le=9999, description="顯示排序（小到大）")
    is_active: bool = Field(default=True, description="是否啟用")


class ProductCategoryUpdate(AutoSchema):
    """[Admin 更新請求] 修改商品分類（全選填）"""

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=PRODUCT_CATEGORY_NAME_MAX_LENGTH,
        description="分類名稱",
        json_schema_extra=omit_null_in_json_schema,
    )
    sort_order: int | None = Field(
        default=None, ge=0, le=9999, description="顯示排序（小到大）", json_schema_extra=omit_null_in_json_schema
    )
    is_active: bool | None = Field(
        default=None,
        description="是否啟用；停用後前台不顯示該分類與其商品，也不可再被商品選用",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> ProductCategoryUpdate:
        reject_explicit_null_fields(self, ("name", "sort_order", "is_active"))
        return self


class ProductCategoryRead(AutoSchema):
    """[回傳格式] 商品分類"""

    id: int = Field(..., description="分類 ID")
    name: str = Field(..., description="分類名稱")
    sort_order: int = Field(..., description="顯示排序")
    is_active: bool = Field(..., description="是否啟用")
