from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field

from app.shared.password import BCRYPT_MAX_PASSWORD_BYTES, validate_bcrypt_password_bytes


@dataclass
class PaginationResult[T]:
    items: Sequence[T]
    total: int
    page: int
    per_page: int
    total_pages: int


@dataclass
class OAuthUserInfo:
    provider: str  # "google" / "github" / ...
    provider_id: str  # 第三方平台的 user ID
    email: str
    name: str
    picture: str | None
    email_verified: bool


ClientUuid = Annotated[
    UUID,
    Field(description="客戶端唯一識別碼（Android 離線同步用；Web 端自動產生）"),
]
PublicUserUuid = Annotated[UUID, Field(description="使用者公開 UUID")]
BcryptPassword = Annotated[
    str,
    Field(max_length=BCRYPT_MAX_PASSWORD_BYTES),
    AfterValidator(validate_bcrypt_password_bytes),
]
