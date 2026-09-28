"""偏好設定 PATCH 契約：各層 null 與未知 key 一律 422，清空請送空陣列（R-018、R-019）。"""

from typing import Any

import pytest
from pydantic import ValidationError

from app.features.user.schemas.admin_schema import UserProfileSimple
from app.features.user.schemas.user_schema import UserProfileUpdate


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"preferences": None},
        {"preferences": {"diet_log": None}},
        {"preferences": {"note": None}},
        {"preferences": {"diet_log": {"search_keywords": None}}},
        {"preferences": {"note": {"tag_shortcuts": None}}},
        {"preferences": {"unknown_module": {}}},
        {"preferences": {"diet_log": {"unknown_leaf": ["x"]}}},
        {"preferences": {"note": {"typo_tag_shortcut": ["x"]}}},
    ],
)
def test_user_profile_update_given_null_or_unknown_preference_key_will_raise_validation_error(
    payload: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        UserProfileUpdate.model_validate(payload)


@pytest.mark.unit
def test_user_profile_update_given_empty_list_will_clear_preference_leaf() -> None:
    """清空偏好清單的正規方式是送空陣列。"""
    body = UserProfileUpdate.model_validate({"preferences": {"diet_log": {"search_keywords": []}}})

    assert body.model_dump(exclude_unset=True) == {"preferences": {"diet_log": {"search_keywords": []}}}


@pytest.mark.unit
def test_user_profile_simple_given_admin_list_will_expose_only_nickname_and_avatar() -> None:
    """Admin 使用者列表只帶管理作業需要的個資，不含性別與申請用途（R-017）。"""
    assert set(UserProfileSimple.model_fields) == {"nickname", "avatar_url"}
