# app/core/types.py
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass
class PaginationResult[T]:
    items: Sequence[T]
    total: int
    page: int
    per_page: int
    total_pages: int


@dataclass
class OAuthUserInfo:
    provider: str       # "google" / "github" / ...
    provider_id: str    # 第三方平台的 user ID
    email: str
    name: str
    picture: str | None
    email_verified: bool
