# tests/services/test_token_service.py
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.core.config import settings
from app.core.constants import RoleName
from app.core.exceptions.types import AuthenticationError, TokenExpiredError
from app.services.token_service import TokenService

# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def service() -> TokenService:
    return TokenService()


@pytest.fixture
def user_uuid() -> str:
    return str(uuid4())


# ──────────────────────────────────────────────
#  create_access_token
# ──────────────────────────────────────────────


class TestCreateAccessToken:
    """TokenService.create_access_token — 簽發 Access Token"""

    def test_returns_string(self, service: TokenService, user_uuid: str) -> None:
        assert isinstance(service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[]), str)

    def test_payload_type_claim_is_access(self, service: TokenService, user_uuid: str) -> None:
        """type claim 必須是 'access'"""
        token = service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[])
        payload = jwt.decode(token, options={"verify_signature": False})
        assert payload["type"] == "access"

    def test_payload_sub_matches_given_subject(self, service: TokenService, user_uuid: str) -> None:
        """sub claim 應等於傳入的 subject"""
        token = service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[])
        payload = jwt.decode(token, options={"verify_signature": False})
        assert payload["sub"] == user_uuid

    def test_coerces_non_string_subject_to_string(self, service: TokenService) -> None:
        """非字串 subject 應自動轉為字串"""
        token = service.create_access_token(12345, role=RoleName.USER.value, modules=[])
        payload = jwt.decode(token, options={"verify_signature": False})
        assert payload["sub"] == "12345"

    def test_expiry_matches_access_token_setting(self, service: TokenService, user_uuid: str) -> None:
        """exp 應等於 now + access_token_expire_minutes（精確到秒）"""
        # JWT exp 是整數秒，截掉 microseconds 才能正確比較
        before = datetime.now(UTC).replace(microsecond=0)
        token = service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[])
        after = datetime.now(UTC).replace(microsecond=0)

        payload = jwt.decode(token, options={"verify_signature": False})
        exp = datetime.fromtimestamp(payload["exp"], tz=UTC)

        expected_delta = timedelta(minutes=settings.JWT.access_token_expire_minutes)
        assert before + expected_delta <= exp <= after + expected_delta + timedelta(seconds=2)


# ──────────────────────────────────────────────
#  create_refresh_token
# ──────────────────────────────────────────────


class TestCreateRefreshToken:
    """TokenService.create_refresh_token — 簽發 Refresh Token"""

    def test_returns_string(self, service: TokenService, user_uuid: str) -> None:
        assert isinstance(service.create_refresh_token(user_uuid), str)

    def test_payload_type_claim_is_refresh(self, service: TokenService, user_uuid: str) -> None:
        """type claim 必須是 'refresh'"""
        token = service.create_refresh_token(user_uuid)
        payload = jwt.decode(token, options={"verify_signature": False})
        assert payload["type"] == "refresh"

    def test_expiry_matches_refresh_token_setting(self, service: TokenService, user_uuid: str) -> None:
        """exp 應等於 now + refresh_token_expire_days（精確到秒）"""
        # JWT exp 是整數秒，截掉 microseconds 才能正確比較
        before = datetime.now(UTC).replace(microsecond=0)
        token = service.create_refresh_token(user_uuid)
        after = datetime.now(UTC).replace(microsecond=0)

        payload = jwt.decode(token, options={"verify_signature": False})
        exp = datetime.fromtimestamp(payload["exp"], tz=UTC)

        expected_delta = timedelta(days=settings.JWT.refresh_token_expire_days)
        assert before + expected_delta <= exp <= after + expected_delta + timedelta(seconds=2)

    def test_refresh_token_expires_later_than_access_token(self, service: TokenService, user_uuid: str) -> None:
        """Refresh token 的過期時間必須晚於 access token"""
        access_exp = jwt.decode(
            service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[]),
            options={"verify_signature": False},
        )["exp"]
        refresh_exp = jwt.decode(service.create_refresh_token(user_uuid), options={"verify_signature": False})["exp"]

        assert refresh_exp > access_exp


# ──────────────────────────────────────────────
#  decode_token  (Access Token)
# ──────────────────────────────────────────────


class TestDecodeToken:
    """TokenService.decode_token — 解析並驗證 Access Token"""

    def test_returns_user_uuid_given_valid_access_token(self, service: TokenService, user_uuid: str) -> None:
        token = service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[])
        payload = service.decode_access_token(token)
        assert payload["sub"] == user_uuid

    def test_raises_when_given_refresh_token(self, service: TokenService, user_uuid: str) -> None:
        """拿 Refresh Token 呼叫應拋出 AuthenticationError（類型不符）"""
        with pytest.raises(AuthenticationError, match="憑證類型錯誤"):
            service.decode_access_token(service.create_refresh_token(user_uuid))

    def test_raises_when_token_is_expired(self, service: TokenService, user_uuid: str) -> None:
        """過期的 Access Token 應拋出 TokenExpiredError"""
        expired = jwt.encode(
            {"exp": datetime.now(UTC) - timedelta(seconds=1), "sub": user_uuid, "type": "access"},
            settings.SECRET_KEY,
            algorithm=settings.JWT.algorithm,
        )
        with pytest.raises(TokenExpiredError, match="憑證已過期"):
            service.decode_access_token(expired)

    def test_raises_when_token_is_malformed(self, service: TokenService) -> None:
        with pytest.raises(AuthenticationError, match="無效的憑證"):
            service.decode_access_token("this.is.not.a.valid.jwt")

    def test_raises_when_token_is_tampered(self, service: TokenService, user_uuid: str) -> None:
        """被竄改的簽名應拋出 AuthenticationError"""
        token = service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[])
        tampered = token[:-5] + "XXXXX"
        with pytest.raises(AuthenticationError, match="無效的憑證"):
            service.decode_access_token(tampered)

    def test_raises_when_sub_claim_is_missing(self, service: TokenService) -> None:
        """缺少 sub claim 的 token 應拋出 AuthenticationError"""
        token = jwt.encode(
            {"exp": datetime.now(UTC) + timedelta(minutes=30), "type": "access"},
            settings.SECRET_KEY,
            algorithm=settings.JWT.algorithm,
        )
        with pytest.raises(AuthenticationError, match="缺少用戶標識"):
            service.decode_access_token(token)


# ──────────────────────────────────────────────
#  verify_refresh_token  (Refresh Token)
# ──────────────────────────────────────────────


class TestVerifyRefreshToken:
    """TokenService.verify_refresh_token — 解析並驗證 Refresh Token"""

    def test_returns_user_uuid_given_valid_refresh_token(self, service: TokenService, user_uuid: str) -> None:
        token = service.create_refresh_token(user_uuid)
        assert service.decode_refresh_token(token) == user_uuid

    def test_raises_when_given_access_token(self, service: TokenService, user_uuid: str) -> None:
        """拿 Access Token 呼叫應拋出 AuthenticationError（類型不符）"""
        with pytest.raises(AuthenticationError, match="憑證類型錯誤"):
            service.decode_refresh_token(service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[]))

    def test_raises_with_relogin_message_when_token_is_expired(self, service: TokenService, user_uuid: str) -> None:
        """過期的 Refresh Token 錯誤訊息應提示重新登入"""
        expired = jwt.encode(
            {"exp": datetime.now(UTC) - timedelta(seconds=1), "sub": user_uuid, "type": "refresh"},
            settings.SECRET_KEY,
            algorithm=settings.JWT.algorithm,
        )
        with pytest.raises(TokenExpiredError, match="請重新登入"):
            service.decode_refresh_token(expired)

    def test_raises_when_token_is_malformed(self, service: TokenService) -> None:
        with pytest.raises(AuthenticationError, match="無效的憑證"):
            service.decode_refresh_token("garbage_token")


# ──────────────────────────────────────────────
#  Cross-type 互換防護
# ──────────────────────────────────────────────


class TestCrossTypeProtection:
    """防止 Access Token 與 Refresh Token 互換使用"""

    def test_access_token_rejected_as_refresh(self, service: TokenService, user_uuid: str) -> None:
        with pytest.raises(AuthenticationError):
            service.decode_refresh_token(service.create_access_token(user_uuid, role=RoleName.USER.value, modules=[]))

    def test_refresh_token_rejected_as_access(self, service: TokenService, user_uuid: str) -> None:
        with pytest.raises(AuthenticationError):
            service.decode_access_token(service.create_refresh_token(user_uuid))
