"""Email 大小寫正規化回歸測試（S6，應用層）。"""

from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.features.auth.schemas.auth_schema import ResendVerificationRequest
from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.user.schemas.user_schema import UserCreate


@pytest.mark.unit
def test_user_create_given_mixed_case_email_will_store_lowercase() -> None:
    user = UserCreate(username="fatkai", email="Bob@Example.COM", password="Secret123", turnstile_token="t")

    assert user.email == "bob@example.com"


@pytest.mark.unit
def test_resend_verification_given_mixed_case_email_will_lowercase() -> None:
    request = ResendVerificationRequest(email="Bob@Example.COM", turnstile_token="t")

    assert request.email == "bob@example.com"


@pytest.mark.unit
def test_pending_registration_email_key_given_different_case_will_share_one_key() -> None:
    store = PendingRegistrationStore(AsyncMock(spec=Redis))

    assert store.email_key("Bob@Example.com") == store.email_key("bob@example.com")
