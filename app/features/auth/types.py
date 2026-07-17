from dataclasses import dataclass

from app.features.auth.schemas.auth_schema import UserInfo


@dataclass(frozen=True, slots=True)
class AuthTokens:
    """僅在後端服務與 endpoint 間傳遞的已簽發 token pair。"""

    access_token: str
    refresh_token: str
    user: UserInfo
