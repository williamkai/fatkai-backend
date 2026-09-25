"""User／Admin 輸入 schema 與 DB 欄位長度對齊的邊界測試（M-B03-01）。"""

import pytest
from pydantic import ValidationError

from app.features.user.schemas.admin_schema import SystemModuleUpdate
from app.features.user.schemas.user_schema import UserCreate, UserProfileUpdate

_EMAIL_PREFIX = "user@"
_EMAIL_SUFFIX = ".example.com"


def _email_of_length(length: int) -> str:
    """以網域標籤湊長度：local part 上限 64、單一網域標籤上限 63，避免被 EmailStr 以其他規則拒絕。"""
    filler = length - len(_EMAIL_PREFIX) - len(_EMAIL_SUFFIX)
    first_label = "a" * min(filler, 63)
    labels = [first_label] if filler <= 63 else [first_label, "b" * (filler - 64)]
    return _EMAIL_PREFIX + ".".join(labels) + _EMAIL_SUFFIX


def _avatar_url_of_length(length: int) -> str:
    prefix = "https://cdn.example.com/"
    return prefix + "a" * (length - len(prefix))


def _validate_user_create(email: str) -> None:
    UserCreate.model_validate(
        {"username": "boundary_user", "email": email, "password": "Secret123", "turnstile_token": "dummy"}
    )


@pytest.mark.unit
@pytest.mark.parametrize(("length", "is_valid"), [(100, True), (101, False)])
def test_user_create_email_given_length_boundary_will_match_users_email_column(length: int, is_valid: bool) -> None:
    """users.email 為 String(100)：100 字元通過，101 字元應在寄驗證信前以 422 拒絕。"""
    email = _email_of_length(length)
    assert len(email) == length
    if is_valid:
        _validate_user_create(email)
        return
    with pytest.raises(ValidationError, match="at most 100"):
        _validate_user_create(email)


@pytest.mark.unit
@pytest.mark.parametrize(("length", "is_valid"), [(2048, True), (2049, False)])
def test_user_profile_update_avatar_url_given_length_boundary_will_match_profile_column(
    length: int, is_valid: bool
) -> None:
    """user_profiles.avatar_url 為 String(2048)：上限+1 應在 flush 前拒絕。"""
    payload = {"avatar_url": _avatar_url_of_length(length)}
    if is_valid:
        assert UserProfileUpdate.model_validate(payload).avatar_url == payload["avatar_url"]
        return
    with pytest.raises(ValidationError, match="at most 2048 characters"):
        UserProfileUpdate.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "is_valid"),
    [("模" * 50, True), ("模" * 51, False), ("", False)],
    ids=["unicode-50", "unicode-51", "empty"],
)
def test_system_module_update_name_given_length_boundary_will_match_module_column(name: str, is_valid: bool) -> None:
    """system_modules.name 為 String(50)（以字元計）：Unicode 50 字通過，51 字與空字串拒絕。"""
    if is_valid:
        assert SystemModuleUpdate.model_validate({"name": name}).name == name
        return
    with pytest.raises(ValidationError):
        SystemModuleUpdate.model_validate({"name": name})
