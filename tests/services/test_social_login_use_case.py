# tests/services/test_social_login_use_case.py
"""SocialLoginUseCase 單元測試（Repository 以 mock）。"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AuthenticationError, ConflictError, DatabaseError
from app.features.auth.services import AuthService, GoogleOAuthService, UserProvisioningService
from app.features.auth.use_cases.social_login_use_case import SocialLoginUseCase
from app.features.user.repositories import UserRepository, UserSocialAccountRepository
from app.shared.types import OAuthUserInfo


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


def _oauth_user_info(name: str = "Test User") -> OAuthUserInfo:
    return OAuthUserInfo(
        provider="google",
        provider_id="google-sub-123",
        email="user@example.com",
        name=name,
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
        social_repo=social_repo,
        user_provisioning=AsyncMock(spec=UserProvisioningService),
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
    social_repo.get_by_provider = AsyncMock(return_value=SimpleNamespace(user=SimpleNamespace(id=1, is_active=False)))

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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_new_oauth_user_given_concurrent_winner_bound_will_return_winner_user(
    mock_db: AsyncMock,
) -> None:
    """
    M-SP2-B01-01：並行 callback 建立同 identity 時，loser 撞 unique 應 rollback 重讀 winner 並視為登入成功，而非 500。
    """
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    winner_user = SimpleNamespace(id=99, is_active=True)
    use_case.user_provisioning.provision_new_user_uncommitted = AsyncMock(side_effect=_raise_db_unique_violation)
    social_repo.get_by_provider = AsyncMock(return_value=SimpleNamespace(user=winner_user))

    result = await use_case._create_new_oauth_user(_oauth_user_info())

    assert result is winner_user
    mock_db.rollback.assert_awaited_once()
    user_repo.get_by_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_new_oauth_user_given_concurrent_winner_inactive_will_raise_authentication_error(
    mock_db: AsyncMock,
) -> None:
    """並行競態的 winner 若已停用，loser 也不可靜默取得 session，仍應拒絕。"""
    use_case, social_repo, _user_repo = _build_use_case(mock_db)
    use_case.user_provisioning.provision_new_user_uncommitted = AsyncMock(side_effect=_raise_db_unique_violation)
    social_repo.get_by_provider = AsyncMock(return_value=SimpleNamespace(user=SimpleNamespace(id=99, is_active=False)))

    with pytest.raises(AuthenticationError, match="帳號已被停用"):
        await use_case._create_new_oauth_user(_oauth_user_info())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_new_oauth_user_given_email_unique_conflict_will_fallback_to_existing_user(
    mock_db: AsyncMock,
) -> None:
    """競態命中的是 User.email unique（而非 social binding）時，仍應退回既有 email user 而非 500。"""
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    winner_user = SimpleNamespace(id=100, is_active=True)
    use_case.user_provisioning.provision_new_user_uncommitted = AsyncMock(side_effect=_raise_db_unique_violation)
    social_repo.get_by_provider = AsyncMock(return_value=None)
    user_repo.get_by_email = AsyncMock(return_value=winner_user)

    result = await use_case._create_new_oauth_user(_oauth_user_info())

    assert result is winner_user
    mock_db.rollback.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_new_oauth_user_given_no_resolvable_winner_will_raise_conflict_error(
    mock_db: AsyncMock,
) -> None:
    """rollback 後仍查無 winner（理論上罕見）時，應回明確 ConflictError 而非未翻譯 500。"""
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    use_case.user_provisioning.provision_new_user_uncommitted = AsyncMock(side_effect=_raise_db_unique_violation)
    social_repo.get_by_provider = AsyncMock(return_value=None)
    user_repo.get_by_email = AsyncMock(return_value=None)

    with pytest.raises(ConflictError, match="請重新登入"):
        await use_case._create_new_oauth_user(_oauth_user_info())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_find_or_create_user_given_existing_email_link_unique_conflict_will_return_winner_binding_user(
    mock_db: AsyncMock,
) -> None:
    """M-B02-01：既有 email 帳號首次綁定時並行 callback 撞 unique，應 rollback 重讀 winner 綁定而非 500。"""
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    existing_user = SimpleNamespace(id=7, is_active=True)
    winner_binding = SimpleNamespace(user=existing_user)
    social_repo.get_by_provider = AsyncMock(side_effect=[None, winner_binding])
    user_repo.get_by_email = AsyncMock(return_value=existing_user)
    social_repo.create_social_account = AsyncMock(side_effect=_raise_db_unique_violation)

    result = await use_case._find_or_create_user(_oauth_user_info())

    assert result is existing_user
    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_find_or_create_user_given_existing_email_link_non_unique_db_error_will_propagate(
    mock_db: AsyncMock,
) -> None:
    """既有帳號綁定時若為非 unique 的 DB 錯誤，不可被競態恢復吞掉，應原樣拋出。"""
    use_case, social_repo, user_repo = _build_use_case(mock_db)
    social_repo.get_by_provider = AsyncMock(return_value=None)
    user_repo.get_by_email = AsyncMock(return_value=SimpleNamespace(id=7, is_active=True))
    social_repo.create_social_account = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await use_case._find_or_create_user(_oauth_user_info())
    mock_db.rollback.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "expected"),
    (
        ("Test User", "Test User"),
        ("  Test User  ", "Test User"),
        ("王" * 51, "王" * 50),
        ("   ", None),
    ),
)
async def test_create_new_oauth_user_given_google_name_will_pass_normalized_nickname(
    mock_db: AsyncMock,
    name: str,
    expected: str | None,
) -> None:
    """S1：Google 顯示名稱超過 UserProfile.nickname 的 50 字時，建立 Profile 前先截斷，避免 commit 時 500。"""
    use_case, _social_repo, _user_repo = _build_use_case(mock_db)
    provision = AsyncMock(return_value=SimpleNamespace(id=1))
    use_case.user_provisioning.provision_new_user_uncommitted = provision

    await use_case._create_new_oauth_user(_oauth_user_info(name))

    call = provision.await_args
    assert call is not None
    assert call.kwargs["nickname"] == expected
