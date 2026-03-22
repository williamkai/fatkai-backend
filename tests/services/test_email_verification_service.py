# tests/services/test_email_verification_service.py

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.core.exceptions.types import BusinessError
from app.core.security import verify_password
from app.models import EmailVerificationToken, User, UserRole
from app.schemas.user_schema import UserCreate
from app.services.email_verification_service import EmailVerificationService


def make_role(*, id: int = 1, name: str = "user") -> UserRole:
    return UserRole(id=id, name=name, display_name="一般會員", is_default=True, permissions=[])


def make_user(*, id: int = 1, is_active: bool = False) -> User:
    role = make_role(id=1)
    return User(
        id=id,
        user_uuid="test-uuid",
        email="user@example.com",
        username="user1",
        password_hash="hashed",
        is_active=is_active,
        role_id=role.id,
    )


def make_token(
    *,
    id: int = 1,
    user_id: int = 1,
    token_hash: str = "tokenhash",
    expires_at: datetime | None = None,
    used_at: datetime | None = None,
    revoked_at: datetime | None = None,
) -> EmailVerificationToken:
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


@pytest.fixture
def user_repo(mocker):
    return mocker.AsyncMock()


@pytest.fixture
def role_repo(mocker):
    return mocker.AsyncMock()


@pytest.fixture
def token_repo(mocker):
    return mocker.AsyncMock()


@pytest.fixture
def email_sender(mocker):
    return mocker.AsyncMock()


@pytest.fixture
def service(user_repo, role_repo, token_repo, email_sender):
    return EmailVerificationService(
        user_repo=user_repo,
        role_repo=role_repo,
        token_repo=token_repo,
        email_sender=email_sender,
    )


class TestEmailVerificationServiceRegister:
    async def test_register_creates_inactive_user_with_hashed_password_and_sends_email(
        self, service, user_repo, role_repo, token_repo, email_sender, mocker
    ):
        user_repo.get_by_email.return_value = None
        user_repo.get_by_username.return_value = None
        role_repo.get_by_name.return_value = make_role(id=10)

        created_user = make_user(id=5, is_active=False)
        user_repo.create.return_value = created_user

        token_repo.create.return_value = None
        token_repo.delete_expired_unused_tokens.return_value = 0
        user_repo.delete_inactive_users_created_before.return_value = 0

        mocker.patch.object(service, "_generate_token", return_value="fixedtoken")

        user_in = UserCreate(username="newuser", email="user@example.com", password="password123")
        result = await service.register_user_with_email_verification(user_in)

        assert result["message"] == "帳號已建立，請到信箱進行驗證"

        created_data = user_repo.create.call_args[0][0]
        assert created_data["is_active"] is False
        assert created_data["role_id"] == 10
        assert created_data["password_hash"] != "password123"
        assert verify_password("password123", created_data["password_hash"])

        token_data = token_repo.create.call_args[0][0]
        assert token_data["user_id"] == created_user.id
        assert token_data["token_hash"] == service._hash_token("fixedtoken")  # noqa: SLF001
        assert token_data["expires_at"] > datetime.now(UTC)

        assert email_sender.send_verification_email.call_count == 1
        to_email = email_sender.send_verification_email.call_args[1]["to_email"]
        verify_link = email_sender.send_verification_email.call_args[1]["verify_link"]
        assert to_email == created_user.email
        assert verify_link == f"{settings.FRONTEND_URL}/verify?token=fixedtoken"


class TestEmailVerificationServiceVerify:
    async def test_verify_email_enables_user_and_marks_token_used(
        self, service, user_repo, role_repo, token_repo, email_sender, mocker
    ):
        # cleanup
        token_repo.delete_expired_unused_tokens.return_value = 0
        user_repo.delete_inactive_users_created_before.return_value = 0

        token_plain = "fixedtoken"
        token_hash = service._hash_token(token_plain)  # noqa: SLF001

        token_record = make_token(
            id=1,
            user_id=7,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            used_at=None,
            revoked_at=None,
        )
        token_repo.get_by_token_hash.return_value = token_record

        inactive_user = make_user(id=7, is_active=False)
        active_user = make_user(id=7, is_active=True)

        user_repo.get_by_id.return_value = inactive_user
        user_repo.update.return_value = active_user

        # 讓 mark_token_used / revoke 的 used_at/revoked_at 不用精準比對
        token_repo.mark_token_used.return_value = None
        token_repo.revoke_tokens_for_user.return_value = 0

        result = await service.verify_email(token_plain)

        user_repo.update.assert_called_once_with(inactive_user.id, {"is_active": True})
        token_repo.mark_token_used.assert_called_once()
        token_repo.revoke_tokens_for_user.assert_called_once()
        assert result.is_active is True
        email_sender.send_verification_email.assert_not_called()


class TestEmailVerificationServiceResend:
    async def test_resend_verification_does_not_leak_when_user_not_found(
        self, service, user_repo, token_repo, email_sender
    ):
        token_repo.delete_expired_unused_tokens.return_value = 0
        user_repo.delete_inactive_users_created_before.return_value = 0
        user_repo.get_by_email.return_value = None

        with pytest.raises(BusinessError) as exc_info:
            await service.resend_verification("missing@example.com")

        assert exc_info.value.code == "RESEND_VERIFICATION_DENIED"
        assert "若帳號存在" in exc_info.value.message
        email_sender.send_verification_email.assert_not_called()
        token_repo.revoke_tokens_for_user.assert_not_called()
        token_repo.create.assert_not_called()

    async def test_resend_verification_sends_email_when_user_is_inactive(
        self, service, user_repo, token_repo, email_sender, mocker
    ):
        token_repo.delete_expired_unused_tokens.return_value = 0
        user_repo.delete_inactive_users_created_before.return_value = 0

        inactive_user = make_user(id=8, is_active=False)
        inactive_user.email = "inactive@example.com"

        user_repo.get_by_email.return_value = inactive_user
        token_repo.revoke_tokens_for_user.return_value = 1
        token_repo.create.return_value = None

        mocker.patch.object(service, "_generate_token", return_value="fixedtoken2")

        result = await service.resend_verification(inactive_user.email)

        assert result["message"] == "已重新寄出驗證信"
        email_sender.send_verification_email.assert_called_once()
        token_repo.create.assert_called_once()
        token_repo.revoke_tokens_for_user.assert_called_once()


class TestEmailVerificationServiceCleanup:
    async def test_cleanup_deletes_expired_token_and_inactive_users(self, service, user_repo, token_repo, monkeypatch):
        monkeypatch.setattr(settings, "EMAIL_VERIFICATION_EXPIRE_HOURS", 1)

        before = datetime.now(UTC)
        token_repo.delete_expired_unused_tokens.return_value = 10
        user_repo.delete_inactive_users_created_before.return_value = 3

        await service.cleanup_expired_unverified_users()

        token_repo.delete_expired_unused_tokens.assert_called_once()
        user_repo.delete_inactive_users_created_before.assert_called_once()

        called_cutoff = user_repo.delete_inactive_users_created_before.call_args[1]["cutoff"]
        expected_cutoff = before - timedelta(hours=1)
        assert abs((called_cutoff - expected_cutoff).total_seconds()) < 5
