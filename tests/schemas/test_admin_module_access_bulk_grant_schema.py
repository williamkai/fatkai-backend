# tests/schemas/test_admin_module_access_bulk_grant_schema.py
"""ModuleAccessBulkGrantInput：`user_ids` 為必填且有上限（L-02 修復／移除全部使用者語意）。"""

import pytest
from pydantic import ValidationError

from app.features.user.schemas.admin_schema import ModuleAccessBulkGrantInput
from app.shared.constants import MODULE_ACCESS_BULK_GRANT_MAX_USERS, ModuleCode


@pytest.mark.unit
def test_bulk_grant_input_given_omitted_user_ids_will_reject() -> None:
    """不再支援省略 user_ids 代表開通給全部使用者，必須明確帶入清單。"""
    with pytest.raises(ValidationError):
        ModuleAccessBulkGrantInput.model_validate({"module_code": ModuleCode.DIET_LOG})


@pytest.mark.unit
def test_bulk_grant_input_given_empty_user_ids_will_reject() -> None:
    with pytest.raises(ValidationError):
        ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[])


@pytest.mark.unit
def test_bulk_grant_input_given_too_many_user_ids_will_reject() -> None:
    with pytest.raises(ValidationError):
        ModuleAccessBulkGrantInput(
            module_code=ModuleCode.DIET_LOG,
            user_ids=list(range(1, MODULE_ACCESS_BULK_GRANT_MAX_USERS + 2)),
        )


@pytest.mark.unit
def test_bulk_grant_input_given_valid_user_ids_will_accept() -> None:
    result = ModuleAccessBulkGrantInput(module_code=ModuleCode.DIET_LOG, user_ids=[1, 2, 3])

    assert result.user_ids == [1, 2, 3]
