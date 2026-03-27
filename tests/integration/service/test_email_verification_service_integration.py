from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import RoleName
from app.core.exceptions.types import BusinessError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import User
from app.repositories.email_verification_token_repo import EmailVerificationTokenRepository
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository
from app.schemas.user_schema import UserCreate
from app.services.email_verification_service import EmailVerificationService


@dataclass
class CapturedEmail:
    to_email: str
    verify_link: str


class FakeEmailSender:
    def __init__(self) -> None:
        self.captured: list[CapturedEmail] = []

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        self.captured.append(CapturedEmail(to_email=to_email, verify_link=verify_link))


def _extract_token_from_verify_link(verify_link: str) -> str:
    # verify_link 格式：{FRONTEND_URL}/verify?token={token_plain}
    # 為了最小依賴，直接用 split 擷取 query token
    query = verify_link.split("?", 1)[1]
    for part in query.split("&"):
        key, _, value = part.partition("=")
        if key == "token":
            return value
    raise AssertionError("verify_link 不包含 token")


def _hash_token(token_plain: str) -> str:
    return hashlib.sha256(token_plain.encode("utf-8")).hexdigest()


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _ensure_default_user_role(session: AsyncSession) -> None:
    role_repo = UserRoleRepository(session)
    existing = await role_repo.get_by_name(RoleName.USER.value)
    if existing:
        return
    await role_repo.create(
        {
            "name": RoleName.USER.value,
            "display_name": "一般會員",
            "is_default": True,
            "permissions": [],
        }
    )

async def _make_verification_service(session: AsyncSession, email_sender: FakeEmailSender) -> EmailVerificationService:
    user_repo = UserRepository(session)
    role_repo = UserRoleRepository(session)
    token_repo = EmailVerificationTokenRepository(session)
    return EmailVerificationService(
        user_repo=user_repo,
        role_repo=role_repo,
        token_repo=token_repo,
        email_sender=email_sender,
    )


async def _register_and_capture_token(
    *,
    session: AsyncSession,
    service: EmailVerificationService,
    user_repo: UserRepository,
    email_sender: FakeEmailSender,
    user_in: UserCreate,
) -> tuple[User, str, str]:
    await service.register_user_with_email_verification(user_in)
    assert len(email_sender.captured) == 1

    verify_link = email_sender.captured[0].verify_link
    token_plain = _extract_token_from_verify_link(verify_link)
    token_hash = _hash_token(token_plain)

    created_user = await user_repo.get_by_email(user_in.email)
    assert created_user is not None
    return created_user, token_plain, token_hash


@pytest.mark.asyncio
async def test_register_and_verify_email_activates_user_and_marks_token_used() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            await _ensure_default_user_role(session)

            email_sender = FakeEmailSender()
            user_repo = UserRepository(session)
            token_repo = EmailVerificationTokenRepository(session)
            service = await _make_verification_service(session, email_sender)

            user_in = UserCreate(
                username="user_integration_email_1",
                email="verify1@example.com",
                password="password123",
            )
            created_user, token_plain, token_hash = await _register_and_capture_token(
                session=session,
                service=service,
                user_repo=user_repo,
                email_sender=email_sender,
                user_in=user_in,
            )

            assert created_user.is_active is False

            token_record_1 = await token_repo.get_by_token_hash(token_hash)
            assert token_record_1 is not None
            assert token_record_1.user_id == created_user.id
            assert token_record_1.used_at is None
            assert token_record_1.revoked_at is None
            assert token_record_1.expires_at > datetime.now(UTC)

            verified_user = await service.verify_email(token_plain)
            assert verified_user.id == created_user.id
            assert verified_user.is_active is True

            token_record_1_after = await token_repo.get_by_token_hash(token_hash)
            assert token_record_1_after is not None
            assert token_record_1_after.used_at is not None

            with pytest.raises(BusinessError, match="我們已重新寄出驗證信"):
                await service.resend_verification(user_in.email)
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_resend_verification_revokes_old_token_and_sends_new() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            await _ensure_default_user_role(session)

            email_sender = FakeEmailSender()
            user_repo = UserRepository(session)
            token_repo = EmailVerificationTokenRepository(session)
            service = await _make_verification_service(session, email_sender)

            user_in = UserCreate(
                username="user_integration_email_2",
                email="verify2@example.com",
                password="password123",
            )
            created_user, token_plain_1, token_hash_1 = await _register_and_capture_token(
                session=session,
                service=service,
                user_repo=user_repo,
                email_sender=email_sender,
                user_in=user_in,
            )
            assert created_user.is_active is False

            resend_result = await service.resend_verification(user_in.email)
            assert "message" in resend_result
            assert len(email_sender.captured) == 2

            verify_link_2 = email_sender.captured[1].verify_link
            token_plain_2 = _extract_token_from_verify_link(verify_link_2)
            token_hash_2 = _hash_token(token_plain_2)

            token_record_1_after = await token_repo.get_by_token_hash(token_hash_1)
            token_record_2_after = await token_repo.get_by_token_hash(token_hash_2)

            assert token_record_1_after is not None
            assert token_record_1_after.revoked_at is not None
            assert token_record_1_after.used_at is None

            assert token_record_2_after is not None
            assert token_record_2_after.revoked_at is None
            assert token_record_2_after.used_at is None
    finally:
        await _drop_schema()

