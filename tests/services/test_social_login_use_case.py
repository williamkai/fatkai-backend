# tests/services/test_social_login_use_case.py
"""SocialLoginUseCase 單元測試（Repository 以 mock）。"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AuthenticationError
from app.features.auth.services import AuthService, GoogleOAuthService
from app.features.auth.use_cases.social_login_use_case import SocialLoginUseCase
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
    UserSocialAccountRepository,
)
from app.shared.types import OAuthUserInfo


def _oauth_user_info() -> OAuthUserInfo:
    return OAuthUserInfo(
        provider="google",
        provider_id="google-sub-123",
        email="user@example.com",
        name="Test User",
        picture=None,
        email_verified=True,
    )


def _build_use_case(
    mock_db: AsyncMock,
) -> tuple[SocialLoginUseCase, AsyncMock, AsyncMock]:
    social_repo = AsyncMock(spec=UserSocialAccountRepository)
    user_repo = AsyncMock(spec=UserRepository)
    use_case = SocialLoginUseCase(
        session=mock_db,
        user_repo=user_repo,
        role_repo=AsyncMock(spec=UserRoleRepository),
        social_repo=social_repo,
        system_module_repo=AsyncMock(spec=SystemModuleRepository),
        user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
        auth_service=AsyncMock(spec=AuthService),
        google_service=AsyncMock(spec=GoogleOAuthService),
    )
    return use_case, social_repo, user_repo


@pytest.mark.unit
@pytest.mark.asyncio
async def test_find_or_create_user_given_inactive_social_user_will_raise_authentication_error(
    mock_db: AsyncMock,
) -> None:
    """路徑 1：social 綁定存在但 user 已停用時應拒絕登入。"""
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    social_repo.get_by_provider = AsyncMock(
        return_value=SimpleNamespace(user=SimpleNamespace(id=1, is_active=False))
    )

    with pytest.raises(AuthenticationError, match="帳號已被停用"):
        await use_case._find_or_create_user(_oauth_user_info())

    user_repo.get_by_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_find_or_create_user_given_inactive_existing_email_user_will_raise_without_linking_social(
    mock_db: AsyncMock,
) -> None:
    """路徑 2：email 已存在但 user 已停用時應拒絕，且不建立 social 綁定。"""
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    social_repo.get_by_provider = AsyncMock(return_value=None)
    user_repo.get_by_email = AsyncMock(return_value=SimpleNamespace(id=2, is_active=False))
    social_repo.create_social_account = AsyncMock()

    with pytest.raises(AuthenticationError, match="帳號已被停用"):
        await use_case._find_or_create_user(_oauth_user_info())

    social_repo.create_social_account.assert_not_called()
    mock_db.commit.assert_not_called()
