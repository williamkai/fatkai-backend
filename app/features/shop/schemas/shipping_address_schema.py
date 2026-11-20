from pydantic import ConfigDict, Field, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import ConvenienceStoreBrand, ShippingKind
from app.shared.schema_validators import reject_explicit_null_fields

_HOME_FIELDS = ("postal_code", "city", "district", "address_line")
_STORE_FIELDS = ("store_brand", "store_id", "store_name", "store_address")


class ShippingAddressCreate(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    kind: ShippingKind
    recipient_name: str = Field(min_length=1, max_length=100)
    recipient_phone: str = Field(min_length=10, max_length=10, pattern=r"^09[0-9]{8}$")
    postal_code: str | None = Field(default=None, min_length=3, max_length=6, pattern=r"^[0-9]{3,6}$")
    city: str | None = Field(default=None, min_length=1, max_length=50)
    district: str | None = Field(default=None, min_length=1, max_length=50)
    address_line: str | None = Field(default=None, min_length=1, max_length=255)
    store_brand: ConvenienceStoreBrand | None = None
    store_id: str | None = Field(default=None, min_length=1, max_length=20)
    store_name: str | None = Field(default=None, min_length=1, max_length=100)
    store_address: str | None = Field(default=None, min_length=1, max_length=255)
    is_default: bool = False

    @model_validator(mode="after")
    def validate_kind_fields(self) -> ShippingAddressCreate:
        required, forbidden = (
            (_HOME_FIELDS, _STORE_FIELDS) if self.kind == ShippingKind.HOME_DELIVERY else (_STORE_FIELDS, _HOME_FIELDS)
        )
        if any(getattr(self, field) is None for field in required):
            raise ValueError("配送種類的必要欄位不可省略或設為 null")
        if any(getattr(self, field) is not None for field in forbidden):
            raise ValueError("不可填寫另一配送種類的欄位")
        return self


class ShippingAddressUpdate(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    recipient_name: str | None = Field(
        default=None, min_length=1, max_length=100, json_schema_extra=omit_null_in_json_schema
    )
    recipient_phone: str | None = Field(
        default=None, min_length=10, max_length=10, pattern=r"^09[0-9]{8}$", json_schema_extra=omit_null_in_json_schema
    )
    postal_code: str | None = Field(default=None, min_length=3, max_length=6, pattern=r"^[0-9]{3,6}$")
    city: str | None = Field(default=None, min_length=1, max_length=50)
    district: str | None = Field(default=None, min_length=1, max_length=50)
    address_line: str | None = Field(default=None, min_length=1, max_length=255)
    store_brand: ConvenienceStoreBrand | None = None
    store_id: str | None = Field(default=None, min_length=1, max_length=20)
    store_name: str | None = Field(default=None, min_length=1, max_length=100)
    store_address: str | None = Field(default=None, min_length=1, max_length=255)
    is_default: bool | None = Field(default=None, json_schema_extra=omit_null_in_json_schema)

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> ShippingAddressUpdate:
        reject_explicit_null_fields(self, ("recipient_name", "recipient_phone", "is_default"))
        return self


class ShippingAddressQuery(AutoSchema):
    kind: ShippingKind | None = None
    store_brand: ConvenienceStoreBrand | None = None


class ShippingAddressRead(AutoSchema):
    id: int
    kind: ShippingKind
    recipient_name: str
    recipient_phone: str
    postal_code: str | None
    city: str | None
    district: str | None
    address_line: str | None
    store_brand: ConvenienceStoreBrand | None
    store_id: str | None
    store_name: str | None
    store_address: str | None
    is_default: bool
