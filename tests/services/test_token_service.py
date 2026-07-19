# tests/services/test_token_service.py
"""TokenService 單元測試（真實 JWT 編解碼與 settings.SECRET_KEY）。"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.exceptions import AuthenticationError, TokenExpiredError
from app.features.auth.services import TokenService
from app.shared.constants import TokenType

_JWT_SECRET = settings.SECRET_KEY.get_secret_value()


@pytest.mark.unit
def test_create_access_token_given_modules_none_will_encode_empty_modules(
    token_service: TokenService,
) -> None:
    """create_access_token：modules 為 None 時 payload 中 modules 為空列表。"""
    raw = token_service.create_access_token(
        subject="uuid-1",
        role="user",
        modules=None,
        uid=1,
        perm_epoch=0,
    )
    payload = token_service.decode_access_token(raw)
    assert payload.get("modules") == []


@pytest.mark.unit
def test_decode_access_token_given_valid_token_will_return_payload_with_uid_and_sub(
    token_service: TokenService,
) -> None:
    """decode_access_token：合法 access token 可回傳 sub、uid、role、modules、type。"""
    raw = token_service.create_access_token(
        subject="uuid-1",
        role="user",
        modules=["a"],
        uid=42,
        perm_epoch=0,
    )
    payload = token_service.decode_access_token(raw)
    assert payload["sub"] == "uuid-1"
    assert payload["uid"] == 42
    assert payload["type"] == TokenType.ACCESS.value
    assert payload.get("role") == "user"
    assert payload.get("modules") == ["a"]
    assert payload.get("perm_epoch") == 0


@pytest.mark.unit
def test_decode_refresh_token_given_valid_token_will_return_payload(token_service: TokenService) -> None:
    """decode_refresh_token：合法 refresh token 可回傳 sub、uid、type（不含 role／modules）。"""
    raw = token_service.create_refresh_token(subject="uuid-2", uid=7)
    payload = token_service.decode_refresh_token(raw)
    assert payload["sub"] == "uuid-2"
    assert payload["uid"] == 7
    assert payload["type"] == TokenType.REFRESH.value


@pytest.mark.unit
def test_decode_access_token_given_refresh_token_will_raise_authentication_error(
    token_service: TokenService,
) -> None:
    """decode_access_token：誤傳 refresh token 時拋 AuthenticationError（憑證類型錯誤）。"""
    raw = token_service.create_refresh_token(subject="x", uid=1)
    with pytest.raises(AuthenticationError, match="憑證類型錯誤"):
        token_service.decode_access_token(raw)


@pytest.mark.unit
def test_decode_refresh_token_given_access_token_will_raise_authentication_error(
    token_service: TokenService,
) -> None:
    """decode_refresh_token：誤傳 access token 時拋 AuthenticationError（憑證類型錯誤）。"""
    raw = token_service.create_access_token(subject="x", role="user", modules=[], uid=1, perm_epoch=0)
    with pytest.raises(AuthenticationError, match="憑證類型錯誤"):
        token_service.decode_refresh_token(raw)


@pytest.mark.unit
def test_decode_access_token_given_expired_token_will_raise_token_expired_error() -> None:
    """decode_access_token：過期 access token 拋 TokenExpiredError（短訊息「憑證已過期」）。"""
    svc = TokenService()
    payload = {
        "exp": datetime.now(UTC) - timedelta(seconds=30),
        "sub": "u",
        "uid": 1,
        "type": TokenType.ACCESS.value,
        "role": "user",
        "modules": [],
    }
    raw = jwt.encode(payload, _JWT_SECRET, algorithm=settings.JWT.algorithm)
    with pytest.raises(TokenExpiredError, match="憑證已過期"):
        svc.decode_access_token(raw)


@pytest.mark.unit
def test_decode_refresh_token_given_expired_token_will_raise_token_expired_error() -> None:
    """decode_refresh_token：過期 refresh token 拋 TokenExpiredError（提示重新登入）。"""
    svc = TokenService()
    payload = {
        "exp": datetime.now(UTC) - timedelta(seconds=30),
        "sub": "u",
        "uid": 1,
        "type": TokenType.REFRESH.value,
    }
    raw = jwt.encode(payload, _JWT_SECRET, algorithm=settings.JWT.algorithm)
    with pytest.raises(TokenExpiredError, match="憑證已過期，請重新登入"):
        svc.decode_refresh_token(raw)


@pytest.mark.unit
def test_decode_access_token_given_malformed_string_will_raise_authentication_error() -> None:
    """decode_access_token：非 JWT 字串拋 AuthenticationError（無效的憑證）。"""
    svc = TokenService()
    with pytest.raises(AuthenticationError, match="無效的憑證"):
        svc.decode_access_token("not-a-valid-jwt")


@pytest.mark.unit
def test_decode_refresh_token_given_malformed_string_will_raise_authentication_error() -> None:
    """decode_refresh_token：非 JWT 字串拋 AuthenticationError（無效的憑證）。"""
    svc = TokenService()
    with pytest.raises(AuthenticationError, match="無效的憑證"):
        svc.decode_refresh_token("garbage.token.here")


@pytest.mark.unit
def test_decode_access_token_given_payload_without_sub_will_raise_authentication_error() -> None:
    """decode_access_token：payload 缺少 sub 時拋 AuthenticationError（缺少用戶標識）。"""
    svc = TokenService()
    payload = {
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "uid": 1,
        "type": TokenType.ACCESS.value,
        "role": "user",
        "modules": [],
    }
    raw = jwt.encode(payload, _JWT_SECRET, algorithm=settings.JWT.algorithm)
    with pytest.raises(AuthenticationError, match="缺少用戶標識"):
        svc.decode_access_token(raw)


@pytest.mark.unit
def test_decode_refresh_token_given_payload_without_sub_will_raise_authentication_error() -> None:
    """decode_refresh_token：payload 缺少 sub 時拋 AuthenticationError（缺少用戶標識）。"""
    svc = TokenService()
    payload = {
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "uid": 1,
        "type": TokenType.REFRESH.value,
    }
    raw = jwt.encode(payload, _JWT_SECRET, algorithm=settings.JWT.algorithm)
    with pytest.raises(AuthenticationError, match="缺少用戶標識"):
        svc.decode_refresh_token(raw)


@pytest.mark.unit
def test_decode_access_token_given_wrong_secret_will_raise_authentication_error() -> None:
    """decode_access_token：簽章金鑰不符時拋 AuthenticationError（無效的憑證）。"""
    svc = TokenService()
    payload = {
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "sub": "u",
        "uid": 1,
        "type": TokenType.ACCESS.value,
        "role": "user",
        "modules": [],
    }
    raw = jwt.encode(
        payload,
        "wrong-secret-key-padded-to-32bytes!!",
        algorithm=settings.JWT.algorithm,
    )
    with pytest.raises(AuthenticationError, match="無效的憑證"):
        svc.decode_access_token(raw)
