"""UserRoleCreate／UserRoleUpdate：display_name 與 permissions 的長度邊界。"""

import pytest
from pydantic import ValidationError

from app.features.user.schemas.admin_schema import UserRoleCreate, UserRoleUpdate
from app.shared.constants import RoleName


@pytest.mark.unit
def test_user_role_create_given_empty_display_name_will_reject() -> None:
    with pytest.raises(ValidationError):
        UserRoleCreate(name=RoleName.USER, display_name="")


@pytest.mark.unit
def test_user_role_create_given_valid_payload_will_accept() -> None:
    result = UserRoleCreate(name=RoleName.USER, display_name="一般會員", permissions=["read"] * 50)

    assert len(result.permissions) == 50


@pytest.mark.unit
@pytest.mark.parametrize(
    "permissions",
    [["read"] * 51, [""], ["x" * 101]],
)
def test_user_role_create_given_out_of_bound_permissions_will_reject(permissions: list[str]) -> None:
    with pytest.raises(ValidationError):
        UserRoleCreate(name=RoleName.USER, display_name="一般會員", permissions=permissions)


@pytest.mark.unit
@pytest.mark.parametrize(
    "permissions",
    [["read"] * 51, [""], ["x" * 101]],
)
def test_user_role_update_given_out_of_bound_permissions_will_reject(permissions: list[str]) -> None:
    with pytest.raises(ValidationError):
        UserRoleUpdate.model_validate({"permissions": permissions})


@pytest.mark.unit
def test_user_role_update_given_valid_permissions_will_accept() -> None:
    assert UserRoleUpdate.model_validate({"permissions": ["read", "write"]}).permissions == ["read", "write"]
