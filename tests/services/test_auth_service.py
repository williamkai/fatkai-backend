# tests/services/test_auth_service.py
"""AuthService 單元測試（Repository / TokenService / Redis 以 mock 或真實 JWT 組合）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthenticationError,
    LogoutRevocationError,
    NotFoundError,
    RedisUnavailableError,
    TokenExpiredError,
)
from app.features.auth.schemas.auth_schema import LoginRequest
from app.features.auth.services import AuthService, TokenService
from app.features.auth.services.permission_epoch_service import PermissionEpochService
from app.features.user.repositories import UserRepository
from app.shared.constants import RoleName
from app.shared.security import TokenUser, hash_password

# 與 app.features.auth.services.auth_service 一致（測試中斷言 Redis key 用）
_BLACKLIST_PREFIX = "token_blacklist:"

_FAKE_ACCESS_JTI = "access-jti-test-1234"
_FAKE_REFRESH_JTI = "refresh-jti-test-5678"
_USER_UUID = "550e8400-e29b-41d4-a716-446655440000"


def _mock_epoch_service(*, current_epoch: int = 0) -> AsyncMock:
    svc = AsyncMock(spec=PermissionEpochService)
    svc.get_current_for_validation = AsyncMock(return_value=current_epoch)
    return svc


def _auth_service(
    mock_db: AsyncMock,
    user_repo: UserRepository | AsyncMock,
    token_service: TokenService,
    mock_redis: AsyncMock,
    permission_epoch_service: AsyncMock | PermissionEpochService | None = None,
) -> AuthService:
    epoch_svc = permission_epoch_service if permission_epoch_service is not None else _mock_epoch_service()
    return AuthService(mock_db, user_repo, token_service, mock_redis, epoch_svc)


def _fake_user(
    *,
    password_plain: str | None = "secret123",
    is_active: bool = True,
    permission_epoch: int = 0,
) -> SimpleNamespace:
    """建立登入／換證用的假使用者（具備 build_token_for_user 所需屬性）。"""
    return SimpleNamespace(
        id=1,
        user_uuid=_USER_UUID,
        username="fatkai",
        nickname="測試",
        gender=None,
        role_name=RoleName.USER,
        active_modules=[],
        permission_epoch=permission_epoch,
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
    svc = _auth_service(mock_db, user_repo, TokenService(), mock_redis)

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
    svc = _auth_service(mock_db, user_repo, TokenService(), mock_redis)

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
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)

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
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)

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
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)

    data = LoginRequest(username="fatkai", password="secret123", turnstile_token="0.x")
    result = await svc.login(data)
    assert result.access_token
    assert result.refresh_token
    assert result.user.username == "fatkai"
    assert result.user.id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_invalid_token_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：無效 JWT 時應由 TokenService 拋出 AuthenticationError（不查 Redis）。"""
    user_repo = AsyncMock(spec=UserRepository)
    svc = _auth_service(mock_db, user_repo, TokenService(), mock_redis)

    mock_redis.exists = AsyncMock(return_value=0)
    with pytest.raises(AuthenticationError, match="無效的憑證"):
        await svc.get_current_user("not-a-valid-jwt")

    mock_redis.exists.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_blacklisted_jti_will_raise_token_expired_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：Redis 黑名單存在該 access token JTI 時應拋 TokenExpiredError（登出／作廢，非權限變更）。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)

    raw = token_service.create_access_token(
        subject=_USER_UUID,
        role="user",
        modules=[],
        uid=1,
        perm_epoch=0,
    )
    # 從真實 token 解出 jti，確認黑名單 key 是以 jti 為準
    import jwt as _jwt

    from app.core.config import settings as _settings

    payload = _jwt.decode(raw, _settings.SECRET_KEY.get_secret_value(), algorithms=[_settings.JWT.algorithm])
    real_jti = payload["jti"]

    mock_redis.exists = AsyncMock(return_value=1)

    with pytest.raises(TokenExpiredError, match="請重新登入"):
        await svc.get_current_user(raw)

    mock_redis.exists.assert_awaited_once_with(f"{_BLACKLIST_PREFIX}{real_jti}")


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
            "jti": _FAKE_ACCESS_JTI,
        }
    )
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    mock_redis.exists = AsyncMock(return_value=0)

    tu = await svc.get_current_user("any-string")

    assert tu.user_id == 7
    assert tu.role_name == ""
    assert tu.active_modules == []
    assert tu.jti == _FAKE_ACCESS_JTI


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_valid_token_will_return_token_user(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：合法 access token 且未黑名單時應回傳 TokenUser（含 role、modules、jti）。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)

    raw = token_service.create_access_token(
        subject=_USER_UUID,
        role="admin",
        modules=["NOTE"],
        uid=99,
        perm_epoch=0,
    )
    mock_redis.exists = AsyncMock(return_value=0)

    tu = await svc.get_current_user(raw)
    assert tu.user_id == 99
    assert tu.user_uuid == "550e8400-e29b-41d4-a716-446655440000"
    assert tu.role_name == "admin"
    assert tu.active_modules == ["NOTE"]
    assert tu.jti  # jti 應為非空字串（UUID4）


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_redis_timeout_will_fail_closed_with_503(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    epoch_service = _mock_epoch_service()
    raw = token_service.create_access_token(subject=_USER_UUID, role="user", modules=[], uid=1, perm_epoch=0)
    mock_redis.exists = AsyncMock(side_effect=RedisTimeoutError("stalled"))
    service = _auth_service(mock_db, user_repo, token_service, mock_redis, epoch_service)

    with pytest.raises(RedisUnavailableError) as caught:
        await service.get_current_user(raw)

    assert caught.value.status_code == 503
    assert isinstance(caught.value.__cause__, RedisTimeoutError)
    epoch_service.get_current_for_validation.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_epoch_cache_timeout_will_fail_closed_with_503(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    epoch_service = _mock_epoch_service()
    epoch_service.get_current_for_validation = AsyncMock(side_effect=RedisTimeoutError("stalled"))
    raw = token_service.create_access_token(subject=_USER_UUID, role="user", modules=[], uid=1, perm_epoch=0)
    mock_redis.exists = AsyncMock(return_value=0)
    service = _auth_service(mock_db, user_repo, token_service, mock_redis, epoch_service)

    with pytest.raises(RedisUnavailableError) as caught:
        await service.get_current_user(raw)

    assert caught.value.status_code == 503
    assert isinstance(caught.value.__cause__, RedisTimeoutError)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_invalid_refresh_token_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：Refresh JWT 無效時應拋 AuthenticationError，且不查 user、不查 Redis。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.set = AsyncMock(return_value=True)
    svc = _auth_service(mock_db, user_repo, TokenService(), mock_redis)

    with pytest.raises(AuthenticationError, match="無效的憑證"):
        await svc.refresh_token("bad-token")

    user_repo.get_by_uuid.assert_not_awaited()
    mock_redis.set.assert_not_awaited()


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
    user_repo.get_full_by_id = AsyncMock(side_effect=NotFoundError(message="使用者不存在"))
    mock_redis.set = AsyncMock(return_value=True)

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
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
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    mock_redis.set = AsyncMock(return_value=True)

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with pytest.raises(AuthenticationError, match="帳號已被停用"):
        await svc.refresh_token(refresh)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_valid_user_will_return_new_tokens(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：refresh JTI 未黑名單時應簽發新 token pair 並回傳新 perm_epoch。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user(permission_epoch=2)
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    mock_redis.set = AsyncMock(return_value=True)
    mock_redis.get = AsyncMock(return_value="refreshing")
    refresh_jti = token_service.decode_refresh_token(refresh)["jti"]

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    result = await svc.refresh_token(refresh)

    assert result.access_token
    assert result.refresh_token
    payload = token_service.decode_access_token(result.access_token)
    assert payload.get("perm_epoch") == 2
    mock_redis.set.assert_awaited_once()
    call_kwargs = mock_redis.set.await_args.kwargs
    assert call_kwargs["nx"] is True
    assert mock_redis.set.await_args.args[0] == f"{_BLACKLIST_PREFIX}{refresh_jti}"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_logout_revoked_jti_after_claim_will_not_issue_new_tokens(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh 佔用舊 refresh JTI 後、簽發前被 logout 覆寫，登出優先，不簽發新 token pair。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user()
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    mock_redis.set = AsyncMock(return_value=True)
    mock_redis.get = AsyncMock(return_value="1")  # logout 的 SETEX 值

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)

    with pytest.raises(AuthenticationError, match="已登出"):
        await svc.refresh_token(refresh)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_redis_error_on_logout_check_will_still_issue_tokens(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """舊 JTI 已被佔用，交錯檢查的 Redis 讀取失敗時不拒絕，避免使用者無法重試。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user()
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    mock_redis.set = AsyncMock(return_value=True)
    mock_redis.get = AsyncMock(side_effect=RedisError("conn"))

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    result = await svc.refresh_token(refresh)

    assert result.access_token
    assert result.refresh_token


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_redis_timeout_will_fail_closed_with_503(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=_fake_user())
    token_service = TokenService()
    refresh = token_service.create_refresh_token(subject=_USER_UUID, uid=1)
    mock_redis.set = AsyncMock(side_effect=RedisTimeoutError("stalled"))
    service = _auth_service(mock_db, user_repo, token_service, mock_redis)

    with pytest.raises(RedisUnavailableError) as caught:
        await service.refresh_token(refresh)

    assert caught.value.status_code == 503
    assert isinstance(caught.value.__cause__, RedisTimeoutError)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_db_error_before_claim_will_not_consume_refresh_jti(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：DB 查詢失敗時不得先佔用 refresh JTI，讓原 token 可重試。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(side_effect=RuntimeError("db down"))
    token_service = TokenService()
    refresh = token_service.create_refresh_token(subject=_USER_UUID, uid=1)
    mock_redis.set = AsyncMock(return_value=True)
    service = _auth_service(mock_db, user_repo, token_service, mock_redis)

    with pytest.raises(RuntimeError, match="db down"):
        await service.refresh_token(refresh)

    mock_redis.set.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_uuid_mismatch_will_reject_without_claim(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：token sub 與 DB User UUID 不一致時拒絕，且不佔用 refresh JTI。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_full_by_id = AsyncMock(return_value=_fake_user())
    token_service = TokenService()
    refresh = token_service.create_refresh_token(subject="00000000-0000-0000-0000-000000000000", uid=1)
    mock_redis.set = AsyncMock(return_value=True)
    service = _auth_service(mock_db, user_repo, token_service, mock_redis)

    with pytest.raises(AuthenticationError, match="憑證使用者資訊不一致"):
        await service.refresh_token(refresh)

    mock_redis.set.assert_not_awaited()


# =====================================================================
# logout
# =====================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_given_valid_token_will_set_redis_blacklist_with_correct_ttl(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：傳入 access/refresh token 時，解碼後各自以對應 TTL 寫入 Redis 黑名單。"""
    from app.core.config import settings

    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(return_value=True)
    token_service = TokenService()
    user = _fake_user()
    access_token = token_service.create_access_token(
        subject=user.user_uuid,
        role=str(user.role_name),
        modules=user.active_modules,
        uid=user.id,
        perm_epoch=user.permission_epoch,
    )
    refresh_token = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    access_jti = token_service.decode_access_token(access_token)["jti"]
    refresh_jti = token_service.decode_refresh_token(refresh_token)["jti"]

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    await svc.logout(access_token=access_token, refresh_token=refresh_token)

    expected_access_ttl = settings.JWT.access_token_expire_minutes * 60
    expected_refresh_ttl = settings.JWT.refresh_token_expire_days * 86400

    calls = mock_redis.setex.await_args_list
    assert len(calls) == 2
    assert calls[0].args == (f"{_BLACKLIST_PREFIX}{access_jti}", expected_access_ttl, "1")
    assert calls[1].args == (f"{_BLACKLIST_PREFIX}{refresh_jti}", expected_refresh_ttl, "1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_given_missing_refresh_token_will_still_revoke_access_jti(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：缺少 refresh token 時仍撤銷 access JTI，且不拋錯（回歸：不讓使用者卡在登出不了）。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(return_value=True)
    token_service = TokenService()
    service = _auth_service(mock_db, user_repo, token_service, mock_redis)
    access = token_service.create_access_token(subject=_USER_UUID, role="user", modules=[], uid=1, perm_epoch=0)

    await service.logout(refresh_token=None, access_token=access)

    mock_redis.setex.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_given_redis_transient_error_will_retry_and_succeed(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：Redis 短暫失敗時重試，成功後不拋錯。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(side_effect=[RedisError("conn"), RedisError("conn"), True])
    token_service = TokenService()
    user = _fake_user()
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with patch("app.features.auth.services.auth_service.asyncio.sleep", new_callable=AsyncMock):
        await svc.logout(refresh_token=token_service.create_refresh_token(subject=user.user_uuid, uid=user.id))

    assert mock_redis.setex.await_count == 3


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_given_redis_persistent_error_will_raise_logout_revocation_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：Redis 持續失敗時拋 LogoutRevocationError。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(side_effect=RedisError("conn"))
    token_service = TokenService()
    user = _fake_user()
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with (
        patch("app.features.auth.services.auth_service.asyncio.sleep", new_callable=AsyncMock),
        pytest.raises(LogoutRevocationError),
    ):
        await svc.logout(refresh_token=token_service.create_refresh_token(subject=user.user_uuid, uid=user.id))

    assert mock_redis.setex.await_count == 3


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_given_access_ok_refresh_redis_fail_will_raise_logout_revocation_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：access 撤銷成功但 refresh 撤銷失敗時拋 LogoutRevocationError。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(
        side_effect=[True, RedisError("conn"), RedisError("conn"), RedisError("conn")],
    )
    token_service = TokenService()
    user = _fake_user()
    access_token = token_service.create_access_token(
        subject=user.user_uuid,
        role=str(user.role_name),
        modules=user.active_modules,
        uid=user.id,
        perm_epoch=user.permission_epoch,
    )
    refresh_token = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with (
        patch("app.features.auth.services.auth_service.asyncio.sleep", new_callable=AsyncMock),
        pytest.raises(LogoutRevocationError),
    ):
        await svc.logout(access_token=access_token, refresh_token=refresh_token)

    assert mock_redis.setex.await_count == 4


@pytest.mark.unit
@pytest.mark.asyncio
async def test_logout_given_invalid_token_will_skip_blacklist(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """logout：解碼失敗的 token 略過，不寫黑名單、不拋錯。"""
    user_repo = AsyncMock(spec=UserRepository)
    mock_redis.setex = AsyncMock(return_value=True)
    token_service = TokenService()

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    await svc.logout(refresh_token="not-a-valid-jwt")

    mock_redis.setex.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_blacklisted_refresh_jti_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：refresh JTI 已被佔用（已登出或已換證）時應拋 AuthenticationError，不簽發 token pair。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user()
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    mock_redis.set = AsyncMock(return_value=None)  # SET NX 失敗：key 已存在

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with pytest.raises(AuthenticationError, match="已登出"):
        await svc.refresh_token(refresh)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_concurrent_claim_will_raise_authentication_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：併發換證時第二個 SET NX 失敗應拒絕換證。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user()
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    mock_redis.set = AsyncMock(return_value=False)

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with pytest.raises(AuthenticationError, match="已登出"):
        await svc.refresh_token(refresh)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_refresh_token_given_zero_remaining_ttl_will_raise_token_expired_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh_token：remaining_ttl <= 0（末秒邊界）時應拋 TokenExpiredError，且不查 DB／Redis。"""
    from datetime import UTC, datetime
    from unittest.mock import patch

    user_repo = AsyncMock(spec=UserRepository)
    token_service = MagicMock(spec=TokenService)
    exp = 1_000_000_000
    token_service.decode_refresh_token = MagicMock(
        return_value={"sub": _USER_UUID, "uid": 1, "jti": _FAKE_REFRESH_JTI, "exp": exp},
    )
    mock_redis.set = AsyncMock(return_value=True)
    frozen_now = datetime.fromtimestamp(exp, tz=UTC)

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis)
    with (
        patch("app.features.auth.services.auth_service.now_utc", return_value=frozen_now),
        pytest.raises(TokenExpiredError, match="憑證已過期，請重新登入"),
    ):
        await svc.refresh_token("any-refresh-token")

    user_repo.get_full_by_id.assert_not_awaited()
    mock_redis.set.assert_not_awaited()


# =====================================================================
# permission epoch 驗證測試
# =====================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_stale_perm_epoch_will_raise_token_expired_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """get_current_user：token perm_epoch 低於當前版本時應拋 TokenExpiredError。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    epoch_svc = _mock_epoch_service(current_epoch=1)
    svc = _auth_service(mock_db, user_repo, token_service, mock_redis, epoch_svc)

    raw = token_service.create_access_token(
        subject=_USER_UUID,
        role="user",
        modules=[],
        uid=1,
        perm_epoch=0,
    )
    mock_redis.exists = AsyncMock(return_value=0)

    with pytest.raises(TokenExpiredError, match="權限已變更"):
        await svc.get_current_user(raw)

    epoch_svc.get_current_for_validation.assert_awaited_once_with(1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_current_user_given_old_token_after_refresh_will_still_raise_token_expired_error(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """refresh 取得新 token 後，舊 access token 仍因 perm_epoch 過期而被拒。"""
    user_repo = AsyncMock(spec=UserRepository)
    token_service = TokenService()
    user = _fake_user(permission_epoch=1)
    old_access = token_service.create_access_token(
        subject=user.user_uuid,
        role=str(user.role_name),
        modules=user.active_modules,
        uid=user.id,
        perm_epoch=0,
    )
    refresh = token_service.create_refresh_token(subject=user.user_uuid, uid=user.id)
    user_repo.get_full_by_id = AsyncMock(return_value=user)
    epoch_svc = _mock_epoch_service(current_epoch=1)
    mock_redis.set = AsyncMock(return_value=True)
    mock_redis.get = AsyncMock(return_value="refreshing")
    mock_redis.exists = AsyncMock(return_value=0)

    svc = _auth_service(mock_db, user_repo, token_service, mock_redis, epoch_svc)
    new_tokens = await svc.refresh_token(refresh)
    new_payload = token_service.decode_access_token(new_tokens.access_token)
    assert new_payload.get("perm_epoch") == 1

    with pytest.raises(TokenExpiredError, match="權限已變更"):
        await svc.get_current_user(old_access)


def _ws_token_user(*, perm_epoch: int = 0) -> TokenUser:
    return TokenUser(user_id=1, user_uuid=_USER_UUID, jti="ws-jti", role_name="user", perm_epoch=perm_epoch)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_session_not_revoked_given_epoch_bumped_after_handshake_will_raise_token_expired(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """WS 握手後被停權（epoch 遞增），後續寫入前重驗必須拒絕。"""
    mock_redis.exists = AsyncMock(return_value=0)
    svc = _auth_service(
        mock_db, AsyncMock(spec=UserRepository), TokenService(), mock_redis, _mock_epoch_service(current_epoch=3)
    )

    with pytest.raises(TokenExpiredError, match="權限已變更"):
        await svc.assert_session_not_revoked(_ws_token_user(perm_epoch=2))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_session_not_revoked_given_logged_out_jti_will_raise_token_expired(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """WS 握手後登出（JTI 進黑名單），後續寫入前重驗必須拒絕。"""
    mock_redis.exists = AsyncMock(return_value=1)
    svc = _auth_service(mock_db, AsyncMock(spec=UserRepository), TokenService(), mock_redis)

    with pytest.raises(TokenExpiredError, match="憑證已失效"):
        await svc.assert_session_not_revoked(_ws_token_user())

    mock_redis.exists.assert_awaited_once_with("token_blacklist:ws-jti")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_session_not_revoked_detached_given_epoch_cache_miss_will_not_touch_request_session(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """watcher 的重驗在 epoch 快取 miss 時只能用短命獨立 Session，不碰請求共用的 Session／Repository。"""
    mock_redis.exists = AsyncMock(return_value=0)
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock(return_value=True)
    request_repo = AsyncMock(spec=UserRepository)
    request_epoch_svc = _mock_epoch_service()
    svc = _auth_service(mock_db, request_repo, TokenService(), mock_redis, request_epoch_svc)

    detached_session = AsyncMock(spec=AsyncSession)
    # session_factory 為可呼叫的 sessionmaker 替身（需自訂 __aenter__/__aexit__），無合適 spec 類別
    session_factory = MagicMock()
    session_factory.return_value.__aenter__ = AsyncMock(return_value=detached_session)
    session_factory.return_value.__aexit__ = AsyncMock(return_value=None)
    detached_repo = AsyncMock(spec=UserRepository)
    detached_repo.get_permission_epoch_by_id = AsyncMock(return_value=2)
    repo_cls = MagicMock(return_value=detached_repo)

    with (
        patch("app.features.auth.services.auth_service.AsyncSessionLocal", session_factory),
        patch("app.features.auth.services.auth_service.UserRepository", repo_cls),
    ):
        await svc.assert_session_not_revoked_detached(_ws_token_user(perm_epoch=2))

    session_factory.assert_called_once_with()
    repo_cls.assert_called_once_with(detached_session)
    detached_repo.get_permission_epoch_by_id.assert_awaited_once_with(1)
    request_epoch_svc.get_current_for_validation.assert_not_awaited()
    request_repo.get_permission_epoch_by_id.assert_not_awaited()
    assert mock_db.mock_calls == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_session_not_revoked_given_current_session_will_pass(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
) -> None:
    """未撤銷的連線照常通過，不檢查 exp。"""
    mock_redis.exists = AsyncMock(return_value=0)
    svc = _auth_service(
        mock_db, AsyncMock(spec=UserRepository), TokenService(), mock_redis, _mock_epoch_service(current_epoch=2)
    )

    await svc.assert_session_not_revoked(_ws_token_user(perm_epoch=2))


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("fault_point", ["initial_get", "backfill_set", "lost_race_reread"])
async def test_get_current_user_given_real_epoch_service_cache_fault_will_fail_closed_with_503(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
    fault_point: str,
) -> None:
    """經實際 PermissionEpochService 的 get／SET NX／lost-race reread 三個故障點，皆不回退 DB 舊 epoch。"""
    error = RedisError(f"{fault_point} down")
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_permission_epoch_by_id = AsyncMock(return_value=0)
    epoch_redis = AsyncMock(spec=Redis)
    if fault_point == "initial_get":
        epoch_redis.get = AsyncMock(side_effect=error)
    elif fault_point == "backfill_set":
        epoch_redis.get = AsyncMock(return_value=None)
        epoch_redis.set = AsyncMock(side_effect=error)
    else:
        epoch_redis.get = AsyncMock(side_effect=[None, error])
        epoch_redis.set = AsyncMock(return_value=False)
    epoch_service = PermissionEpochService(user_repo=user_repo, redis=epoch_redis)
    token_service = TokenService()
    raw = token_service.create_access_token(subject=_USER_UUID, role="user", modules=[], uid=1, perm_epoch=0)
    mock_redis.exists = AsyncMock(return_value=0)
    service = _auth_service(mock_db, user_repo, token_service, mock_redis, epoch_service)

    with pytest.raises(RedisUnavailableError) as caught:
        await service.get_current_user(raw)

    assert caught.value.status_code == 503
    assert caught.value.code == "SYS_REDIS_UNAVAILABLE"
    assert caught.value.__cause__ is error
