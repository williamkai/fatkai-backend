from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.features.user.models import UserProfile
from app.features.user.repositories import UserRepository
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserCredentials, ApiUserFactory

_BASE = "/v1/users"
_ME = _BASE + "/me"
_MODULES = _BASE + "/modules"
_FOOD_LIB = ModuleCode.FOOD_LIB.value

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str


@pytest.mark.parametrize(
    ("method", "path"),
    [
        pytest.param("GET", _ME, id="me"),
        pytest.param("GET", _MODULES, id="modules"),
        pytest.param("POST", f"{_MODULES}/{_FOOD_LIB}/apply", id="apply-module"),
    ],
)
async def test_user_endpoints_given_missing_credentials_will_return_authentication_error(
    async_client: AsyncClient,
    method: str,
    path: str,
) -> None:
    response = await async_client.request(method, path)

    assert response.status_code == 401
    assert response.json() == {
        "result": False,
        "code": "AUTH_FAILED",
        "message": "未提供認證 Cookie",
        "data": None,
    }


async def test_target_weight_given_profile_patches_will_persist_validate_and_clear(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)

    updated = await async_client.patch(_ME, headers=headers, json={"target_weight_kg": "72.555"})
    assert _profile(updated).get("target_weight_kg") == 72.56
    await _assert_target_weight(async_client, headers, expected=72.56)

    invalid = await async_client.patch(_ME, headers=headers, json={"target_weight_kg": 10})
    _assert_validation_error(invalid)
    await _assert_target_weight(async_client, headers, expected=72.56)

    cleared = await async_client.patch(_ME, headers=headers, json={"target_weight_kg": None})
    assert _profile(cleared).get("target_weight_kg") is None
    await _assert_target_weight(async_client, headers, expected=None)


async def test_profile_patch_given_flush_failure_will_keep_existing_profile_values(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-123：既有 Profile 的寫入在 flush 後失敗，整筆回滾，舊欄位與 preferences 保留。"""
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))
    seeded = await async_client.patch(_ME, headers=headers, json={"target_weight_kg": 70, "nickname": "舊暱稱"})
    assert _profile(seeded).get("target_weight_kg") == 70.0
    original = UserRepository.update_profile

    async def flush_then_fail(self: UserRepository, *args: Any, **kwargs: Any) -> None:
        await original(self, *args, **kwargs)
        raise DatabaseError()

    monkeypatch.setattr(UserRepository, "update_profile", flush_then_fail)
    failed = await async_client.patch(_ME, headers=headers, json={"target_weight_kg": 80, "nickname": "新暱稱"})
    monkeypatch.undo()

    assert failed.status_code == 500
    profile = _profile(await async_client.get(_ME, headers=headers))
    assert (profile.get("target_weight_kg"), profile.get("nickname")) == (70.0, "舊暱稱")


async def test_profile_patch_given_first_write_flush_failure_will_not_leave_profile_row(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-123：首次建立 Profile 的寫入失敗後，不得殘留半套 Profile 列。"""
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))
    async with transactional_session_factory() as session:
        await session.execute(delete(UserProfile).where(UserProfile.user_id == credentials.user_id))
        await session.flush()
    original = UserRepository.update_profile

    async def flush_then_fail(self: UserRepository, *args: Any, **kwargs: Any) -> None:
        await original(self, *args, **kwargs)
        raise DatabaseError()

    monkeypatch.setattr(UserRepository, "update_profile", flush_then_fail)
    failed = await async_client.patch(_ME, headers=headers, json={"target_weight_kg": 80})
    monkeypatch.undo()

    assert failed.status_code == 500
    async with transactional_session_factory() as session:
        remaining = await session.scalar(
            select(func.count()).select_from(UserProfile).where(UserProfile.user_id == credentials.user_id)
        )
    assert remaining == 0


async def test_profile_patch_given_null_fields_will_reject_required_and_clear_nullable(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))
    initial = {
        "nickname": "凱",
        "purpose": "測試",
        "gender": "M",
        "birthday": "1995-05-20",
        "avatar_url": "https://example.com/avatar.png",
        "target_weight_kg": 70,
    }
    assert _profile(await async_client.patch(_ME, headers=headers, json=initial)).get("nickname") == "凱"

    for field_name in ("carbs_ratio", "protein_ratio", "fat_ratio", "goal_type", "calorie_offset"):
        response = await async_client.patch(_ME, headers=headers, json={field_name: None})
        _assert_validation_error(response)

    nullable_fields = ("nickname", "purpose", "gender", "birthday", "avatar_url", "target_weight_kg")
    cleared = _profile(
        await async_client.patch(_ME, headers=headers, json={field_name: None for field_name in nullable_fields})
    )
    assert all(cleared.get(field_name) is None for field_name in nullable_fields)
    assert (cleared.get("carbs_ratio"), cleared.get("protein_ratio"), cleared.get("fat_ratio")) == (50, 20, 30)
    assert (cleared.get("goal_type"), cleared.get("calorie_offset")) == ("maintain", 0)


async def test_preferences_given_profile_patches_will_survive_nickname_update_and_validate_limit(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)
    expected_keywords = ["全家", "雞胸肉"]

    preferences = await async_client.patch(
        _ME,
        headers=headers,
        json={"preferences": {"diet_log": {"search_keywords": expected_keywords}}},
    )
    assert _search_keywords(preferences) == expected_keywords
    await _assert_profile_preferences(async_client, headers, expected_keywords, nickname=None)

    nickname = await async_client.patch(_ME, headers=headers, json={"nickname": "測試暱稱"})
    assert _profile(nickname).get("nickname") == "測試暱稱"
    assert _search_keywords(nickname) == expected_keywords
    await _assert_profile_preferences(async_client, headers, expected_keywords, nickname="測試暱稱")

    invalid = await async_client.patch(
        _ME,
        headers=headers,
        json={"preferences": {"diet_log": {"search_keywords": [f"k{i}" for i in range(13)]}}},
    )
    _assert_validation_error(invalid)
    await _assert_profile_preferences(async_client, headers, expected_keywords, nickname="測試暱稱")


async def test_note_tag_shortcuts_given_profile_patches_will_survive_nickname_update_and_validate_limit(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)
    expected_tags = ["旅行", "健身"]

    preferences = await async_client.patch(
        _ME,
        headers=headers,
        json={"preferences": {"note": {"tag_shortcuts": expected_tags}}},
    )
    assert _tag_shortcuts(preferences) == expected_tags
    await _assert_profile_tag_shortcuts(async_client, headers, expected_tags, nickname=None)

    nickname = await async_client.patch(_ME, headers=headers, json={"nickname": "測試暱稱"})
    assert _profile(nickname).get("nickname") == "測試暱稱"
    assert _tag_shortcuts(nickname) == expected_tags
    await _assert_profile_tag_shortcuts(async_client, headers, expected_tags, nickname="測試暱稱")

    invalid = await async_client.patch(
        _ME,
        headers=headers,
        json={"preferences": {"note": {"tag_shortcuts": [f"t{i}" for i in range(13)]}}},
    )
    _assert_validation_error(invalid)
    await _assert_profile_tag_shortcuts(async_client, headers, expected_tags, nickname="測試暱稱")


async def test_food_lib_application_given_admin_grant_will_require_reauth_and_activate_module(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    original_tokens = await _login_with_refresh(async_client, credentials)
    user_headers = auth_headers(original_tokens.access_token)

    await _assert_food_lib_status(async_client, user_headers, expected="none")
    await _apply_food_lib(async_client, user_headers)
    await _assert_food_lib_status(async_client, user_headers, expected="pending")

    admin_token = await async_cookie_login(
        async_client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    await _grant_food_lib(async_client, auth_headers(admin_token), credentials.user_id)

    await _assert_stale_permission_epoch(async_client, user_headers)
    refreshed_tokens = await _refresh_tokens(async_client, original_tokens.refresh_token)
    assert refreshed_tokens.access_token != original_tokens.access_token
    assert refreshed_tokens.refresh_token != original_tokens.refresh_token
    await _assert_stale_permission_epoch(async_client, user_headers)

    refreshed_headers = auth_headers(refreshed_tokens.access_token)
    await _assert_food_lib_status(async_client, refreshed_headers, expected="active")
    me = _success_object(await async_client.get(_ME, headers=refreshed_headers))
    assert _required_str_list(me, "active_modules") == [_FOOD_LIB]


async def _assert_target_weight(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    expected: float | None,
) -> None:
    response = await client.get(_ME, headers=headers)
    assert _profile(response).get("target_weight_kg") == expected


async def _assert_profile_preferences(
    client: AsyncClient,
    headers: dict[str, str],
    expected_keywords: list[str],
    *,
    nickname: str | None,
) -> None:
    response = await client.get(_ME, headers=headers)
    assert _profile(response).get("nickname") == nickname
    assert _search_keywords(response) == expected_keywords


async def _assert_profile_tag_shortcuts(
    client: AsyncClient,
    headers: dict[str, str],
    expected_tags: list[str],
    *,
    nickname: str | None,
) -> None:
    response = await client.get(_ME, headers=headers)
    assert _profile(response).get("nickname") == nickname
    assert _tag_shortcuts(response) == expected_tags


async def _assert_food_lib_status(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    expected: str,
) -> None:
    modules = _success_items(await client.get(_MODULES, headers=headers))
    matching = [item for item in modules if item.get("code") == _FOOD_LIB]
    assert len(matching) == 1
    assert matching[0].get("current_status") == expected


async def _apply_food_lib(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.post(f"{_MODULES}/{_FOOD_LIB}/apply", headers=headers)
    assert _success_object(response) == {"status": "pending", "detail": "申請已送出"}


async def _grant_food_lib(client: AsyncClient, headers: dict[str, str], user_id: int) -> None:
    response = await client.post(
        f"/v1/admin/modules/users/{user_id}/modules/grant",
        headers=headers,
        json={"module_code": _FOOD_LIB},
    )
    data = _success_object(response)
    assert data.get("user_id") == user_id
    assert data.get("module_code") == _FOOD_LIB
    assert data.get("status") == "active"


async def _assert_stale_permission_epoch(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get(_MODULES, headers=headers)
    assert response.status_code == 401
    assert response.json() == {
        "result": False,
        "code": "AUTH_TOKEN_EXPIRED",
        "message": "權限已變更，請重新換證",
        "data": None,
    }


async def _login_with_refresh(client: AsyncClient, credentials: ApiUserCredentials) -> TokenPair:
    response = await client.post(
        "/v1/auth/login",
        json={
            "username": credentials.username,
            "password": credentials.password,
            "turnstile_token": "dummy",
        },
    )
    _success_object(response)
    tokens = _cookie_pair(client)
    client.cookies.clear()
    return tokens


async def _refresh_tokens(client: AsyncClient, refresh_token: str) -> TokenPair:
    response = await client.post("/v1/auth/refresh", headers={"Cookie": f"refresh_token={refresh_token}"})
    _success_object(response)
    tokens = _cookie_pair(client)
    client.cookies.clear()
    return tokens


def _cookie_pair(client: AsyncClient) -> TokenPair:
    access_token = client.cookies.get("access_token")
    refresh_token = client.cookies.get("refresh_token")
    assert access_token
    assert refresh_token
    return TokenPair(access_token=access_token, refresh_token=refresh_token)


def _profile(response: Response) -> dict[str, object]:
    return _required_object(_success_object(response), "profile")


def _search_keywords(response: Response) -> list[str]:
    profile = _profile(response)
    preferences = _required_object(profile, "preferences")
    diet_log = _required_object(preferences, "diet_log")
    return _required_str_list(diet_log, "search_keywords")


def _tag_shortcuts(response: Response) -> list[str]:
    profile = _profile(response)
    preferences = _required_object(profile, "preferences")
    note = _required_object(preferences, "note")
    return _required_str_list(note, "tag_shortcuts")


def _assert_validation_error(response: Response) -> None:
    assert response.status_code == 422
    body = _json_object(response)
    assert {key: body.get(key) for key in ("result", "code")} == {
        "result": False,
        "code": "VALIDATION_ERROR",
    }
    assert isinstance(body.get("message"), str)
    assert isinstance(body.get("data"), list)


def _success_object(response: Response) -> dict[str, object]:
    data = _success_value(response)
    assert isinstance(data, dict)
    assert all(isinstance(key, str) for key in data)
    return cast(dict[str, object], data)


def _success_items(response: Response) -> list[dict[str, object]]:
    data = _success_value(response)
    assert isinstance(data, list)
    assert all(isinstance(item, dict) for item in data)
    return cast(list[dict[str, object]], data)


def _success_value(response: Response) -> object:
    assert response.status_code == 200
    body = _json_object(response)
    assert {key: body.get(key) for key in ("result", "code", "message")} == {
        "result": True,
        "code": "SUCCESS",
        "message": "Success",
    }
    return body.get("data")


def _json_object(response: Response) -> dict[str, object]:
    body: object = response.json()
    assert isinstance(body, dict)
    assert all(isinstance(key, str) for key in body)
    return cast(dict[str, object], body)


def _required_object(data: Mapping[str, object], key: str) -> dict[str, object]:
    value = data.get(key)
    assert isinstance(value, dict)
    assert all(isinstance(item_key, str) for item_key in value)
    return cast(dict[str, object], value)


def _required_str_list(data: Mapping[str, object], key: str) -> list[str]:
    value = data.get(key)
    assert isinstance(value, list)
    assert all(isinstance(item, str) for item in value)
    return cast(list[str], value)


def _required_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    assert isinstance(value, str)
    assert value
    return value


async def test_food_recommendation_preferences_given_patches_will_merge_replace_and_reject_invalid(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)
    headers = auth_headers(token)
    first = {
        "calories": {"mode": "target", "lower_tolerance_pct": 20, "upper_tolerance_pct": 20},
        "vendor_ids": [1, 2],
        "exclude_allergens": ["milk"],
    }

    created = await async_client.patch(_ME, headers=headers, json={"preferences": {"food_recommendation": first}})
    assert created.status_code == 200
    assert _food_recommendation(created)["vendor_ids"] == [1, 2]

    replaced = await async_client.patch(
        _ME,
        headers=headers,
        json={
            "preferences": {
                "food_recommendation": {"vendor_ids": [3], "protein": {"mode": "max_only", "upper_tolerance_g": 5}}
            }
        },
    )
    merged = _food_recommendation(replaced)
    assert merged["vendor_ids"] == [3]
    assert merged["exclude_allergens"] == ["milk"]
    assert _required_object(merged, "calories")["mode"] == "target"
    assert _required_object(merged, "protein")["mode"] == "max_only"

    await async_client.patch(_ME, headers=headers, json={"preferences": {"diet_log": {"search_keywords": ["全家"]}}})
    me = await async_client.get(_ME, headers=headers)
    assert _food_recommendation(me)["vendor_ids"] == [3]
    assert _search_keywords(me) == ["全家"]

    for invalid in (
        {"food_recommendation": None},
        {"food_recommendation": {"vendor_ids": None}},
        {"food_recommendation": {"unknown": 1}},
        {"food_recommendation": {"vendor_ids": list(range(1, 12))}},
        {"food_recommendation": {"exclude_allergens": ["milk"] * 14}},
        {"food_recommendation": {"calories": {"mode": "target", "lower_tolerance_pct": 20}}},
    ):
        _assert_validation_error(await async_client.patch(_ME, headers=headers, json={"preferences": invalid}))
    after = await async_client.get(_ME, headers=headers)
    assert _food_recommendation(after)["vendor_ids"] == [3]


def _food_recommendation(response: Response) -> dict[str, object]:
    preferences = _required_object(_profile(response), "preferences")
    return _required_object(preferences, "food_recommendation")
