# tests/utility/factory.py
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.models import EmailVerificationToken, User, UserRole


def make_role(*, id: int = 1, name: str = "user", is_default: bool = True) -> UserRole:
    """建立測試用 UserRole。"""
    return UserRole(
        id=id,
        name=name,
        display_name="一般會員" if name == "user" else "超級管理員",
        is_default=is_default,
        permissions=[] if name != "admin" else ["all"],
    )


def make_user(
    *,
    id: int = 1,
    is_active: bool = True,
    email: str | None = None,
    username: str | None = None,
    role: UserRole | None = None,
) -> User:
    """建立測試用 User（預設已啟用）。"""
    if role is None:
        role = make_role(id=1)
    user = User(
        id=id,
        user_uuid=str(uuid4()),
        email=email or f"user{id}@example.com",
        username=username or f"user{id}",
        password_hash="hashed",
        is_active=is_active,
        role_id=role.id,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    return user


def make_verification_token(
    *,
    id: int = 1,
    user_id: int = 1,
    token_hash: str = "tokenhash",
    expires_at: datetime | None = None,
    used_at: datetime | None = None,
    revoked_at: datetime | None = None,
) -> EmailVerificationToken:
    """建立測試用 EmailVerificationToken（預設有效）。"""
    if expires_at is None:
        expires_at = datetime.now(UTC) + timedelta(hours=1)
    return EmailVerificationToken(
        id=id,
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
        used_at=used_at,
        revoked_at=revoked_at,
    )
