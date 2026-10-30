from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Annotated
from uuid import UUID

from pydantic import AfterValidator, EmailStr, Field

from app.shared.constants import Allergen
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


def _dedupe_allergens(values: list[Allergen]) -> list[Allergen]:
    """過敏原保留首次出現順序並去除重複。"""
    return list(dict.fromkeys(values))


ClientUuid = Annotated[
    UUID,
    Field(description="客戶端唯一識別碼（PWA 離線同步用；Web 端自動產生）"),
]
PublicUserUuid = Annotated[UUID, Field(description="使用者公開 UUID")]
# Email 入口一律轉小寫：同一信箱不因大小寫被視為兩個帳號；資料庫另以 ck_users_email_lowercase 保證儲存值皆為小寫
NormalizedEmail = Annotated[EmailStr, AfterValidator(lambda value: value.lower())]
BcryptPassword = Annotated[
    str,
    Field(max_length=BCRYPT_MAX_PASSWORD_BYTES),
    AfterValidator(validate_bcrypt_password_bytes),
]
TurnstileToken = Annotated[str, Field(min_length=1, max_length=2048)]
# 過敏原清單保序去重，上限由列舉成員數推導
DedupedAllergenList = Annotated[list[Allergen], Field(max_length=len(Allergen)), AfterValidator(_dedupe_allergens)]

if TYPE_CHECKING:
    # SQLAlchemy 2.0 的 joinedload()／selectinload()／noload() 回傳型別，也是 Load.options() 的參數型別；
    # 公開的 LoaderOption 太寬，無法傳入巢狀 .options(*opts)，故只在型別檢查時引用
    from sqlalchemy.orm.strategy_options import _AbstractLoad

# Repository loader helper 的回傳型別
LoaderOptions = tuple["_AbstractLoad", ...]

# PWA 本地鏡像同步的 keyset 游標：搭配 since 使用，定位上一頁最後一筆的 (updated_at, id)
SyncAfterId = Annotated[
    int | None,
    Field(
        default=None,
        ge=1,
        title="游標 ID",
        description=(
            "上一頁最後一筆的 id，需與 since（該筆的 updated_at）一起送出；"
            "帶入時改用 (updated_at, id) keyset 分頁並忽略 page，翻頁途中資料被更新也不會漏資料"
        ),
    ),
]


def validate_sync_cursor(since: datetime | None, after_id: int | None) -> None:
    """after_id 必須搭配 since：keyset 游標需要完整的 (updated_at, id)。"""
    if after_id is not None and since is None:
        raise ValueError("after_id 需與 since 一起提供")
