from dataclasses import dataclass
from enum import Enum, auto
from typing import NotRequired, TypedDict

from app.features.auth.schemas.auth_schema import UserInfo


@dataclass(frozen=True, slots=True)
class AuthTokens:
    """僅在後端服務與 endpoint 間傳遞的已簽發 token pair。"""

    access_token: str
    refresh_token: str
    user: UserInfo


class PendingRegistrationData(TypedDict):
    """Redis 暫存的待驗證註冊資料；不含密碼（密碼於驗證成功後由使用者本人設定）。"""

    email: str
    username: str


class NewUserData(TypedDict):
    """建立新 User 時的固定欄位（role_id 由 UserProvisioningService 補上）。"""

    email: str
    username: NotRequired[str | None]
    password_hash: NotRequired[str | None]
    is_active: NotRequired[bool]


class PendingRegistrationConflict(Enum):
    """建立待驗證註冊資料時發生的唯一性衝突。"""

    EMAIL = auto()
    USERNAME = auto()
