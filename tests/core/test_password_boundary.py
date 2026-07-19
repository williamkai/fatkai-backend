from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.core.config import AdminConfig
from app.core.exceptions import AuthenticationError, PasswordTooLongError
from app.features.auth.schemas.auth_schema import LoginRequest
from app.features.user.schemas.user_schema import UserCreate
from app.shared.security import hash_password, verify_password


def _ascii_password(byte_count: int) -> str:
    return "Aa1" + "x" * (byte_count - 3)


def _multibyte_password(byte_count: int) -> str:
    return "Aa1" + "密" * 22 + "x" * (byte_count - 69)


_PASSWORD_CASES: list[object] = [
    pytest.param(factory(size), size <= 72, id=f"{name}-{size}")
    for name, factory in (("ascii", _ascii_password), ("multibyte", _multibyte_password))
    for size in (71, 72, 73)
]


def _validate_request_schemas(password: str) -> None:
    UserCreate.model_validate(
        {
            "username": "boundary_user",
            "email": "boundary@example.com",
            "password": password,
            "turnstile_token": "dummy",
        }
    )
    LoginRequest.model_validate({"username": "boundary_user", "password": password, "turnstile_token": "dummy"})


@pytest.mark.unit
@pytest.mark.parametrize(("password", "is_valid"), _PASSWORD_CASES)
def test_password_request_schemas_given_utf8_byte_boundary_will_enforce_bcrypt_limit(
    password: str,
    is_valid: bool,
) -> None:
    if is_valid:
        _validate_request_schemas(password)
        return
    with pytest.raises(ValidationError):
        _validate_request_schemas(password)


@pytest.mark.unit
@pytest.mark.parametrize(("password", "is_valid"), _PASSWORD_CASES)
def test_admin_config_given_utf8_byte_boundary_will_hide_invalid_secret(
    password: str,
    is_valid: bool,
) -> None:
    payload = {"username": "admin", "email": "admin@example.com", "password": password}
    if is_valid:
        config = AdminConfig.model_validate(payload)
        assert config.password.get_secret_value() == password
        assert password not in repr(config)
        return
    with pytest.raises(ValidationError, match="72 bytes") as caught:
        AdminConfig.model_validate(payload)
    assert password not in str(caught.value)


@pytest.mark.unit
def test_password_adapter_given_72_multibyte_bytes_will_hash_and_verify() -> None:
    password = _multibyte_password(72)

    password_hash = hash_password(password)

    assert verify_password(password, password_hash) is True


@pytest.mark.unit
@pytest.mark.parametrize(
    ("operation", "expected_error"),
    [
        pytest.param(hash_password, PasswordTooLongError, id="hash"),
        pytest.param(lambda password: verify_password(password, "$2b$12$invalid"), AuthenticationError, id="verify"),
    ],
)
def test_password_adapter_given_73_bytes_will_raise_typed_error_without_secret(
    operation: Callable[[str], object],
    expected_error: type[Exception],
) -> None:
    password = _multibyte_password(73)

    with pytest.raises(expected_error) as caught:
        operation(password)

    assert password not in str(caught.value)
    assert isinstance(caught.value.__cause__, ValueError)
