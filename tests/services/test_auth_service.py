# tests/services/test_auth_service.py
"""AuthService 單元測試（Repository / TokenService / Redis 以 mock 或真實 JWT 組合）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.shared.constants import RoleName
from app.core.exceptions.types import AuthenticationError, NotFoundError, TokenExpiredError
from app.shared.security import hash_password
from app.features.auth.schemas.auth_schema import LoginRequest
from app.features.auth.services.auth_service import AuthService
from app.features.auth.services.token_service import TokenService
from app.features.user.repositories import UserRepository

# 與 app.features.auth.services.auth_service._BLACKLIST_PREFIX 一致（測試中斷言 Redis key 用）
_BLACKLIST_PREFIX = "token_blacklist:"


def _fake_user(
    *,
    password_plain: str | None = "secret123",
    is_active: bool = True,
) -> SimpleNamespace:
    """建立登入／換證用的假使用者（具備 _build_token 所需屬性）。"""
    return SimpleNamespace(
        id=1,
        user_uuid="550e8400-e29b-41d4-a716-446655440000",
        username="fatkai",
        nickname="測試",
        role_name=RoleName.USER,
        active_modules=[],
        password_hash=hash_password(password_plain) if password_plain else None,
        is_active=is_active,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_login_given_user_not_found_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """login：get_by_username 回傳 None 時應視為帳密錯誤，拋 AuthenticationError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_username = AsyncMock(return_value=None)
    svc = AuthService(mock_db, user_repo, TokenService(), mock_redis)

    data = LoginRequest(username="nobody", password="secret123", turnstile_token="0.x")
    with pytest.raises(AuthenticationError, match="帳號或密碼錯誤"):
        await svc.login(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_login_given_user_without_password_hash_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """login：使用者無 password_hash（例如第三方帳號）時應拋 AuthenticationError（帳號或密碼錯誤）。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_username = AsyncMock(return_value=_fake_user(password_plain=None))
    svc = AuthService(mock_db, user_repo, TokenService(), mock_redis)

    data = LoginRequest(username="fatkai", password="anything", turnstile_token="0.x")
    with pytest.raises(AuthenticationError, match="帳號或密碼錯誤"):
        await svc.login(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_login_given_wrong_password_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """login：密碼與雜湊不符時應拋 AuthenticationError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_username = AsyncMock(return_value=_fake_user())
    token_service = TokenService()
    svc = AuthService(mock_db, user_repo, token_service, mock_redis)

    data = LoginRequest(username="fatkai", password="wrong-pass", turnstile_token="0.x")
    with pytest.raises(AuthenticationError, match="帳號或密碼錯誤"):
        await svc.login(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_login_given_inactive_user_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """login：帳號已停用時應拋 AuthenticationError（帳號已被停用）。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_username = AsyncMock(return_value=_fake_user(is_active=False))
    token_service = TokenService()
    svc = AuthService(mock_db, user_repo, token_service, mock_redis)

    data = LoginRequest(username="fatkai", password="secret123", turnstile_token="0.x")
    with pytest.raises(AuthenticationError, match="帳號已被停用"):
        await svc.login(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_login_given_valid_credentials_will_return_token_pair(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """login：帳密正確且啟用時應回傳 access/refresh 與 UserInfo（_build_token）。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_username = AsyncMock(return_value=_fake_user())
    token_service = TokenService()
    svc = AuthService(mock_db, user_repo, token_service, mock_redis)

    data = LoginRequest(username="fatkai", password="secret123", turnstile_token="0.x")
    result = await svc.login(data)
    assert result.access_token
    assert result.refresh_token
    assert result.token_type == "bearer"
    assert result.user.username == "fatkai"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_invalid_token_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：無效 JWT 時應由 TokenService 拋出 AuthenticationError（不查 Redis）。"""
    user_repo = AsyncMock(spec=UserRepository)
    svc = AuthService(mock_db, user_repo, TokenService(), mock_redis)

    mock_redis.exists = AsyncMock(return_value=0)
    with pytest.raises(AuthenticationError, match="無效的憑證"):
        await svc.get_current_user("not-a-valid-jwt")

    mock_redis.exists.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_blacklisted_uuid_will_raise_token_expired_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：Redis 黑名單存在該 user_uuid 時應拋 TokenExpiredError（請重新換證）。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    svc = AuthService(mock_db, user_repo, token_service, mock_redis)

    raw = token_service.create_access_token(
        subject="550e8400-e29b-41d4-a716-446655440000",
        role="user",
        modules=[],
        uid=1,
    )
    mock_redis.exists = AsyncMock(return_value=1)

    with pytest.raises(TokenExpiredError, match="請重新換證"):
        await svc.get_current_user(raw)

    mock_redis.exists.assert_awaited_once_with(f"{_BLACKLIST_PREFIX}550e8400-e29b-41d4-a716-446655440000")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_payload_without_role_modules_will_use_defaults(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：JWT payload 缺少 role、modules 時應 fallback 為空字串與空列表。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = MagicMock(spec=TokenService)
    token_service.decode_access_token = MagicMock(
        return_value={
            "uid": 7,
            "sub": "550e8400-e29b-41d4-a716-446655440000",
        }
    )
    svc = AuthService(mock_db, user_repo, token_service, mock_redis)
    mock_redis.exists = AsyncMock(return_value=0)

    tu = await svc.get_current_user("any-string")

    assert tu.user_id == 7
    assert tu.role_name == ""
    assert tu.active_modules == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_valid_token_will_return_token_user(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：合法 access token 且未黑名單時應回傳 TokenUser（含 role、modules）。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    svc = AuthService(mock_db, user_repo, token_service, mock_redis)

    raw = token_service.create_access_token(
        subject="550e8400-e29b-41d4-a716-446655440000",
        role="admin",
        modules=["NOTE"],
        uid=99,
    )
    mock_redis.exists = AsyncMock(return_value=0)

    tu = await svc.get_current_user(raw)
    assert tu.user_id == 99
    assert tu.user_uuid == "550e8400-e29b-41d4-a716-446655440000"
    assert tu.role_name == "admin"
    assert tu.active_modules == ["NOTE"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_invalid_refresh_token_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：Refresh JWT 無效時應拋 AuthenticationError，且不查 user、不刪黑名單。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_uuid = AsyncMock()
    mock_redis.delete = AsyncMock(return_value=0)
    svc = AuthService(mock_db, user_repo, TokenService(), mock_redis)

    with pytest.raises(AuthenticationError, match="無效的憑證"):
        await svc.refresh_token("bad-token")

    user_repo.get_by_uuid.assert_not_awaited()
    mock_redis.delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_unknown_user_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：payload 有效但 DB 查無使用者時應拋 AuthenticationError（用戶不存在）。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    refresh = token_service.create_refresh_token(subject="unknown-uuid", uid=1)
    user_repo.get_by_uuid = AsyncMock(side_effect=NotFoundError(message="使用者不存在"))
    mock_redis.exists = AsyncMock(return_value=0)  # 未被列入黑名單

    svc = AuthService(mock_db, user_repo, token_service, mock_redis)
    with pytest.raises(AuthenticationError, match="用戶不存在"):
        await svc.refresh_token(refresh)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_inactive_user_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：使用者存在但已停用時應拋 AuthenticationError（帳號已被停用），且不刪黑名單。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user(is_active=False)
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    user_repo.get_by_uuid = AsyncMock(return_value=user)
    mock_redis.exists = AsyncMock(return_value=0)  # 未被列入黑名單
    mock_redis.delete = AsyncMock(return_value=0)

    svc = AuthService(mock_db, user_repo, token_service, mock_redis)
    with pytest.raises(AuthenticationError, match="帳號已被停用"):
        await svc.refresh_token(refresh)

    mock_redis.delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_valid_user_will_clear_blacklist_and_return_tokens(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：使用者有效時應刪除該 UUID 的黑名單 key、簽發新 token 並回傳。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user()
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    user_repo.get_by_uuid = AsyncMock(return_value=user)
    mock_redis.exists = AsyncMock(return_value=0)  # 未被列入黑名單
    mock_redis.delete = AsyncMock(return_value=1)

    svc = AuthService(mock_db, user_repo, token_service, mock_redis)
    result = await svc.refresh_token(refresh)

    mock_redis.delete.assert_awaited_once_with(f"{_BLACKLIST_PREFIX}{user.user_uuid}")
    assert result.access_token
    assert result.refresh_token


# =====================================================================
# logout
# =====================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_will_set_redis_blacklist_with_ttl(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：應呼叫 redis.setex 並以 user_uuid 作為 key，TTL = refresh_token_expire_days * 86400。"""
    from app.core.config import settings

    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(return_value=True)

    svc = AuthService(mock_db, user_repo, TokenService(), mock_redis)
    await svc.logout("test-uuid-1234")

    expected_ttl = settings.JWT.refresh_token_expire_days * 86400
    mock_redis.setex.assert_awaited_once_with(
        f"{_BLACKLIST_PREFIX}test-uuid-1234",
        expected_ttl,
        "1",
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_blacklisted_user_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：已登出的使用者（在黑名單中）嘗試換證時應拋 AuthenticationError，且不查 DB。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user()
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    mock_redis.exists = AsyncMock(return_value=1)  # 已被列入黑名單

    svc = AuthService(mock_db, user_repo, token_service, mock_redis)
    with pytest.raises(AuthenticationError, match="已登出"):
        await svc.refresh_token(refresh)

    user_repo.get_by_uuid.assert_not_awaited()
