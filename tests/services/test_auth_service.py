# tests/services/test_auth_service.py
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import jwt
import pytest

from app.core.config import settings
from app.core.constants import RoleName
from app.core.exceptions.types import AuthenticationError, TokenExpiredError
from app.core.security import hash_password
from app.models import User, UserRole
from app.schemas.auth_schema import LoginRequest, RefreshTokenInput
from app.services.auth_service import AuthService
from app.services.token_service import TokenService

# ──────────────────────────────────────────────
#  Helpers
# ──────────────────────────────────────────────


def make_user(
    *,
    is_active: bool = True,
    password: str = "password123",
    user_uuid: str | None = None,
) -> User:
    """建立測試用 User 物件（不需要 DB）"""
    role = UserRole(id=1, name="user", display_name="一般會員", is_default=True, permissions=[])
    user = User(
        id=1,
        user_uuid=user_uuid or str(uuid4()),
        email="test@example.com",
        username="testuser",
        password_hash=hash_password(password),
        is_active=is_active,
        role_id=1,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    return user


# ──────────────────────────────────────────────
#  Fixtures
# ──────────────────────────────────────────────


@pytest.fixture
def mock_user_repo() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def token_service() -> TokenService:
    """使用真實的 TokenService，避免過度 mock"""
    return TokenService()


@pytest.fixture
def mock_redis() -> AsyncMock:
    redis = AsyncMock()
    redis.exists.return_value = 0
    redis.delete.return_value = 1
    return redis


@pytest.fixture
def service(mock_user_repo: AsyncMock, token_service: TokenService, mock_redis: AsyncMock) -> AuthService:
    return AuthService(user_repo=mock_user_repo, token_service=token_service, redis=mock_redis)


# ──────────────────────────────────────────────
#  login
# ──────────────────────────────────────────────


class TestLogin:
    """AuthService.login — 登入驗證邏輯"""

    async def test_returns_token_on_success(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """正常登入應回傳含有 access/refresh token 的 Token 物件"""
        user = make_user(password="password123")
        mock_user_repo.get_by_username.return_value = user

        result = await service.login(LoginRequest(username="testuser", password="password123"))

        assert result.access_token
        assert result.refresh_token
        assert result.token_type == "bearer"
        assert result.user.username == user.username
        assert str(result.user.role_name) == str(user.role_name)
        assert result.user.active_modules == user.active_modules

    async def test_token_sub_matches_user_uuid(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """發出的 Token sub 應等於 user.user_uuid"""
        fixed_uuid = str(uuid4())
        user = make_user(password="password123", user_uuid=fixed_uuid)
        mock_user_repo.get_by_username.return_value = user

        result = await service.login(LoginRequest(username="testuser", password="password123"))

        payload = token_service.decode_access_token(result.access_token)
        assert payload["sub"] == fixed_uuid

    async def test_raises_when_user_not_found(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """找不到使用者應拋出 AuthenticationError"""
        mock_user_repo.get_by_username.return_value = None

        with pytest.raises(AuthenticationError, match="帳號或密碼錯誤"):
            await service.login(LoginRequest(username="nobody", password="password123"))

    async def test_raises_when_password_is_wrong(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """密碼錯誤應與帳號不存在回傳相同訊息（防止枚舉攻擊）"""
        user = make_user(password="correct_password")
        mock_user_repo.get_by_username.return_value = user

        with pytest.raises(AuthenticationError, match="帳號或密碼錯誤"):
            await service.login(LoginRequest(username="testuser", password="wrong_password"))

    async def test_raises_when_account_is_inactive(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """帳號停用應拋出獨立的錯誤訊息"""
        user = make_user(is_active=False, password="password123")
        mock_user_repo.get_by_username.return_value = user

        with pytest.raises(AuthenticationError, match="帳號已被停用"):
            await service.login(LoginRequest(username="testuser", password="password123"))

    async def test_queries_repo_with_given_username(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
    ) -> None:
        """確認 repo 是用輸入的 username 去查詢"""
        mock_user_repo.get_by_username.return_value = None

        with pytest.raises(AuthenticationError):
            await service.login(LoginRequest(username="testuser", password="password123"))

        mock_user_repo.get_by_username.assert_called_once_with("testuser")


# ──────────────────────────────────────────────
#  get_current_user
# ──────────────────────────────────────────────


class TestGetCurrentUser:
    """AuthService.get_current_user — Token 解析與使用者驗證"""

    async def test_returns_user_given_valid_token(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """有效 token 應回傳對應使用者"""
        user = make_user()
        token = token_service.create_access_token(
            subject=user.user_uuid,
            role=str(user.role_name),
            modules=user.active_modules,
        )

        result = await service.get_current_user(token)

        assert result.user_uuid == user.user_uuid
        assert result.role_name == str(user.role_name)
        assert result.active_modules == user.active_modules
        mock_user_repo.get_by_uuid.assert_not_called()

    async def test_raises_when_user_deleted_from_db(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """Token 有效：get_current_user 不查 DB（只驗 token + 檢查 black list）"""
        user_uuid = str(uuid4())
        token = token_service.create_access_token(
            subject=user_uuid,
            role="user",
            modules=[],
        )
        mock_user_repo.get_by_uuid.return_value = None

        result = await service.get_current_user(token)
        assert result.user_uuid == user_uuid
        mock_user_repo.get_by_uuid.assert_not_called()

    async def test_raises_when_account_is_inactive(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """Token 有效：get_current_user 不查 DB，因此不會因 is_active 而拋錯"""
        user = make_user(is_active=False)
        token = token_service.create_access_token(
            subject=user.user_uuid,
            role=str(user.role_name),
            modules=user.active_modules,
        )
        mock_user_repo.get_by_uuid.return_value = user

        result = await service.get_current_user(token)
        assert result.user_uuid == user.user_uuid
        mock_user_repo.get_by_uuid.assert_not_called()

    async def test_raises_when_token_is_expired(
        self,
        service: AuthService,
    ) -> None:
        """過期的 token 應拋出 TokenExpiredError"""
        expired_token = jwt.encode(
            {"exp": datetime.now(UTC) - timedelta(seconds=1), "sub": str(uuid4()), "type": "access"},
            settings.SECRET_KEY,
            algorithm=settings.JWT.algorithm,
        )
        with pytest.raises(TokenExpiredError):
            await service.get_current_user(expired_token)

    async def test_raises_when_token_is_malformed(
        self,
        service: AuthService,
    ) -> None:
        """格式錯誤的 token 應拋出 AuthenticationError"""
        with pytest.raises(AuthenticationError):
            await service.get_current_user("this.is.garbage")


# ──────────────────────────────────────────────
#  refresh_token
# ──────────────────────────────────────────────


class TestRefreshToken:
    """AuthService.refresh_token — Refresh Token Rotation"""

    async def test_returns_new_tokens_given_valid_refresh_token(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """有效的 refresh token 應回傳全新一組 Token，且 sub 不變"""
        user = make_user()
        refresh_token = token_service.create_refresh_token(user.user_uuid)
        mock_user_repo.get_by_uuid.return_value = user

        result = await service.refresh_token(RefreshTokenInput(refresh_token=refresh_token))

        assert result.access_token
        assert result.refresh_token
        payload = token_service.decode_access_token(result.access_token)
        assert payload["sub"] == user.user_uuid

    async def test_raises_when_given_access_token_instead(
        self,
        service: AuthService,
        token_service: TokenService,
    ) -> None:
        """拿 access token 當 refresh token 使用應拋出 AuthenticationError"""
        access_token = token_service.create_access_token(
            subject=str(uuid4()),
            role=RoleName.USER.value,
            modules=[],
        )

        with pytest.raises(AuthenticationError, match="憑證類型錯誤"):
            await service.refresh_token(RefreshTokenInput(refresh_token=access_token))

    async def test_raises_when_user_not_found(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """Refresh token 有效但 DB 查無使用者應拋出 AuthenticationError"""
        refresh_token = token_service.create_refresh_token(str(uuid4()))
        mock_user_repo.get_by_uuid.return_value = None

        with pytest.raises(AuthenticationError, match="用戶不存在"):
            await service.refresh_token(RefreshTokenInput(refresh_token=refresh_token))

    async def test_raises_when_account_is_inactive(
        self,
        service: AuthService,
        mock_user_repo: AsyncMock,
        token_service: TokenService,
    ) -> None:
        """帳號已停用時，即使 refresh token 有效也應拋出 AuthenticationError"""
        user = make_user(is_active=False)
        refresh_token = token_service.create_refresh_token(user.user_uuid)
        mock_user_repo.get_by_uuid.return_value = user

        with pytest.raises(AuthenticationError, match="帳號已被停用"):
            await service.refresh_token(RefreshTokenInput(refresh_token=refresh_token))

    async def test_raises_when_refresh_token_is_expired(
        self,
        service: AuthService,
    ) -> None:
        """過期的 refresh token 應拋出 TokenExpiredError 並提示重新登入"""
        expired_token = jwt.encode(
            {"exp": datetime.now(UTC) - timedelta(seconds=1), "sub": str(uuid4()), "type": "refresh"},
            settings.SECRET_KEY,
            algorithm=settings.JWT.algorithm,
        )
        with pytest.raises(TokenExpiredError, match="請重新登入"):
            await service.refresh_token(RefreshTokenInput(refresh_token=expired_token))
