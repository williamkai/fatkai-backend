from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, ConfigDict, Field, model_validator

from app.features.date_invite.constants import LOCATION_NOTE_MAX_LENGTH
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.schema_validators import reject_explicit_null_fields


def _require_http_url(value: str) -> str:
    """只允許 http/https 且含 host 的網址，擋掉 javascript:、data: 等 scheme（訪客端會以 href 綁定）。"""
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("網址必須是 http 或 https 開頭")
    return value


HttpUrlStr = Annotated[str, AfterValidator(_require_http_url)]


class LocationCreate(AutoSchema):
    """[建立請求] 新增地點庫項目"""

    name: str = Field(..., min_length=1, max_length=100, description="地點名稱")
    address: str | None = Field(None, max_length=255, description="地址")
    note: str | None = Field(None, max_length=LOCATION_NOTE_MAX_LENGTH, description="備註")
    image_url: HttpUrlStr | None = Field(None, max_length=2048, description="外部圖片網址")
    image_file_id: int | None = Field(None, description="已上傳圖片的檔案資源ID")
    map_url: HttpUrlStr | None = Field(None, max_length=2048, description="外部地圖連結（如 Google Maps 分享網址）")


class LocationUpdate(AutoSchema):
    """[更新請求] 修改地點庫項目 (全選填)"""

    name: str | None = Field(
        None, min_length=1, max_length=100, description="地點名稱", json_schema_extra=omit_null_in_json_schema
    )
    address: str | None = Field(None, max_length=255, description="地址")
    note: str | None = Field(None, max_length=LOCATION_NOTE_MAX_LENGTH, description="備註")
    image_url: HttpUrlStr | None = Field(None, max_length=2048, description="外部圖片網址")
    image_file_id: int | None = Field(None, description="已上傳圖片的檔案資源ID")
    map_url: HttpUrlStr | None = Field(None, max_length=2048, description="外部地圖連結")

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> LocationUpdate:
        reject_explicit_null_fields(self, ("name",))
        return self


class LocationRead(AutoSchema):
    """[回傳格式] 地點庫詳細資訊"""

    id: int
    name: str
    address: str | None
    note: str | None
    image_url: str | None
    image_file_id: int | None
    map_url: str | None


class FinalizedLocationUpdate(AutoSchema):
    """[更新請求] 僅修正定案地點快照的圖片；其餘欄位不可修改。"""

    model_config = ConfigDict(extra="forbid")

    image_url: HttpUrlStr | None = Field(None, max_length=2048, description="外部圖片網址")
    image_file_id: int | None = Field(None, description="已上傳圖片的檔案資源ID")
