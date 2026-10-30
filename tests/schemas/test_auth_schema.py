import pytest
from pydantic import ValidationError

from app.features.auth.constants import EMAIL_VERIFICATION_TOKEN_LENGTH, EMAIL_VERIFICATION_TOKEN_PATTERN
from app.features.auth.schemas.auth_schema import CompleteRegistrationRequest, UserInfo
from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.user.schemas.user_schema import UserCreate
from app.shared.constants import Gender

_VALID_PASSWORD = "Secret123"


@pytest.mark.unit
def test_complete_registration_request_given_generated_token_will_accept_exact_contract() -> None:
    token = PendingRegistrationStore.generate_token()

    request = CompleteRegistrationRequest(token=token, password=_VALID_PASSWORD)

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
def test_complete_registration_request_given_non_generated_shape_will_reject(token: str) -> None:
    with pytest.raises(ValidationError):
        CompleteRegistrationRequest(token=token, password=_VALID_PASSWORD)


@pytest.mark.unit
def test_verify_email_token_pattern_given_contract_will_remain_anchored() -> None:
    assert EMAIL_VERIFICATION_TOKEN_PATTERN == r"^[A-Za-z0-9_-]{43}$"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("password", "message"),
    [
        ("Short1", "at least 8"),
        ("alllowercase1", "大寫字母"),
        ("ALLUPPERCASE1", "小寫字母"),
        ("NoDigitsHere", "數字"),
        ("Aa1" + "x" * 70, "72"),
    ],
    ids=["too-short", "no-uppercase", "no-lowercase", "no-digit", "over-72-bytes"],
)
def test_complete_registration_request_given_weak_password_will_reject(password: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        CompleteRegistrationRequest(token=PendingRegistrationStore.generate_token(), password=password)


@pytest.mark.unit
def test_user_create_given_password_field_will_ignore_it_so_registrant_cannot_preset_password() -> None:
    """註冊請求不再有 password 欄位；多送的欄位不會被存進任何地方。"""
    user = UserCreate.model_validate(
        {"username": "fatkai", "email": "bob@example.com", "turnstile_token": "t", "password": "Secret123"}
    )

    assert not hasattr(user, "password")


@pytest.mark.unit
def test_user_info_given_gender_value_will_validate_against_gender_enum() -> None:
    base = {"id": 1, "user_uuid": "u", "role_name": "user"}

    assert UserInfo.model_validate({**base, "gender": "M"}).gender == Gender.MALE
    assert UserInfo.model_validate(base).gender is None
    with pytest.raises(ValidationError):
        UserInfo.model_validate({**base, "gender": "male"})
