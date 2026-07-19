import pytest
from pydantic import ValidationError

from app.features.auth.constants import EMAIL_VERIFICATION_TOKEN_LENGTH, EMAIL_VERIFICATION_TOKEN_PATTERN
from app.features.auth.schemas.auth_schema import VerifyEmailRequest
from app.features.auth.services.pending_registration_store import PendingRegistrationStore


@pytest.mark.unit
def test_verify_email_request_given_generated_token_will_accept_exact_contract() -> None:
    token = PendingRegistrationStore.generate_token()

    request = VerifyEmailRequest(token=token)

    assert request.token == token
    assert len(token) == EMAIL_VERIFICATION_TOKEN_LENGTH


@pytest.mark.unit
@pytest.mark.parametrize(
    "token",
    [
        "A" * (EMAIL_VERIFICATION_TOKEN_LENGTH - 1),
        "A" * (EMAIL_VERIFICATION_TOKEN_LENGTH + 1),
        "A" * (EMAIL_VERIFICATION_TOKEN_LENGTH - 1) + "=",
        "A" * (EMAIL_VERIFICATION_TOKEN_LENGTH - 1) + "/",
        "測" * EMAIL_VERIFICATION_TOKEN_LENGTH,
    ],
)
def test_verify_email_request_given_non_generated_shape_will_reject(token: str) -> None:
    with pytest.raises(ValidationError):
        VerifyEmailRequest(token=token)


@pytest.mark.unit
def test_verify_email_token_pattern_given_contract_will_remain_anchored() -> None:
    assert EMAIL_VERIFICATION_TOKEN_PATTERN == r"^[A-Za-z0-9_-]{43}$"
