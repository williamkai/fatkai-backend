from __future__ import annotations

from collections.abc import Mapping
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response
from redis.exceptions import RedisError

from app.core.config import settings
from app.shared.constants import MODULE_CATALOG, ModuleAccessStatus, ModuleCode, RoleName
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserCredentials, ApiUserFactory, LegacyRoleFactory

_ADMIN = f"{settings.API_V1_STR}/admin"
_ROLES = f"{_ADMIN}/roles"
_MODULES = f"{_ADMIN}/modules/"
_USERS = f"{_ADMIN}/users"
_USERS_ME = f"{settings.API_V1_STR}/users/me"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_admin_roles_given_bootstrap_catalog_will_list_update_and_reject_invalid_changes(
    async_client: AsyncClient,
) -> None:
    headers = await _admin_auth_headers(async_client)
    roles = await _get_roles(async_client, headers)
    user_role = _role_by_name(roles, RoleName.USER)
    admin_role = _role_by_name(roles, RoleName.ADMIN)
    _assert_role(user_role, name=RoleName.USER, display_name="一般會員", is_default=True)
    _assert_role(admin_role, name=RoleName.ADMIN, display_name="超級管理員", is_default=False)

    create_response = await async_client.post(
        f"{_ROLES}/",
        headers=headers,
        json={"name": "editor_api", "display_name": "API 編輯者", "permissions": [], "is_default": False},
    )
    _assert_validation_error(create_response, location="name", field="name")

    update_response = await async_client.patch(
        f"{_ROLES}/{_required_int(user_role, 'id')}",
        headers=headers,
        json={"display_name": "一般會員（已更新）"},
    )
    _assert_role(_object_data(update_response), RoleName.USER, "一般會員（已更新）", True)
    updated_user_role = _role_by_name(await _get_roles(async_client, headers), RoleName.USER)
    _assert_role(updated_user_role, RoleName.USER, "一般會員（已更新）", True)

    for null_field in ("display_name", "permissions", "is_default"):
        null_response = await async_client.patch(
            f"{_ROLES}/{_required_int(user_role, 'id')}",
            headers=headers,
            json={null_field: None},
        )
        _assert_validation_error(null_response, location="body", field=null_field)
    unchanged_user_role = _role_by_name(await _get_roles(async_client, headers), RoleName.USER)
    _assert_role(unchanged_user_role, RoleName.USER, "一般會員（已更新）", True)

    default_response = await async_client.patch(
        f"{_ROLES}/{_required_int(admin_role, 'id')}",
        headers=headers,
        json={"is_default": True},
    )
    _assert_app_error(default_response, 400, "BIZ_RULE_VIOLATION", "僅 user 角色可設為公開註冊預設角色")
    unchanged_admin_role = _role_by_name(await _get_roles(async_client, headers), RoleName.ADMIN)
    _assert_role(unchanged_admin_role, RoleName.ADMIN, "超級管理員", False)

    clear_default_response = await async_client.patch(
        f"{_ROLES}/{_required_int(user_role, 'id')}",
        headers=headers,
        json={"is_default": False},
    )
    _assert_app_error(
        clear_default_response, 400, "BIZ_RULE_VIOLATION", "註冊預設角色不可清空，請改為將另一個 user 角色設為 default"
    )
    still_default_user_role = _role_by_name(await _get_roles(async_client, headers), RoleName.USER)
    _assert_role(still_default_user_role, RoleName.USER, "一般會員（已更新）", True)


async def test_admin_roles_given_legacy_custom_role_will_reject_bound_delete_with_conflict(
    async_client: AsyncClient,
    legacy_role_factory: LegacyRoleFactory,
) -> None:
    headers = await _admin_auth_headers(async_client)

    unbound_role_id = await legacy_role_factory.create_unbound(name="legacy_unbound")
    unbound_delete = await async_client.delete(f"{_ROLES}/{unbound_role_id}", headers=headers)
    assert _success_data(unbound_delete) is True
    roles_after_unbound_delete = await _get_roles(async_client, headers)
    assert all(role.get("id") != unbound_role_id for role in roles_after_unbound_delete)

    bound_role_id = await legacy_role_factory.create_bound(name="legacy_bound")
    bound_delete = await async_client.delete(f"{_ROLES}/{bound_role_id}", headers=headers)
    _assert_app_error(bound_delete, 409, "RES_CONFLICT", "此角色仍有使用者綁定，請先移轉使用者後再刪除")
    roles_after_bound_delete = await _get_roles(async_client, headers)
    assert any(role.get("id") == bound_role_id for role in roles_after_bound_delete)


async def test_admin_module_access_given_regular_user_will_grant_list_revoke_and_log(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    headers = await _admin_auth_headers(async_client)
    module_code = ModuleCode.EXERCISE_LIB
    module = await _get_module(async_client, headers, module_code)
    module_id = _required_int(module, "id")

    granted = await _grant_access(async_client, headers, credentials, module_code)
    _assert_access_record(granted, credentials, module_code, ModuleAccessStatus.ACTIVE, module_id)
    records = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_access_set(records, credentials, {module_code: ModuleAccessStatus.ACTIVE})

    user_headers = auth_headers(await async_login(async_client, credentials))
    assert (await async_client.get(_USERS_ME, headers=user_headers)).status_code == 200
    revoked = await _revoke_access(async_client, headers, credentials, module_code)
    _assert_access_record(revoked, credentials, module_code, ModuleAccessStatus.REVOKED, module_id)
    stale_response = await async_client.get(_USERS_ME, headers=user_headers)
    _assert_app_error(stale_response, 401, "AUTH_TOKEN_EXPIRED", "權限已變更，請重新換證")
    records = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_access_set(records, credentials, {module_code: ModuleAccessStatus.REVOKED})

    logs = await _get_access_logs(
        async_client,
        headers,
        expected_total=1,
        module_code=module_code,
        status=ModuleAccessStatus.REVOKED,
    )
    _assert_access_set(logs, credentials, {module_code: ModuleAccessStatus.REVOKED})


async def test_admin_users_given_regular_user_will_enforce_superuser_and_validate_status_patch(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    user_token = await async_login(async_client, credentials)
    forbidden_response = await async_client.get(
        f"{_USERS}/",
        headers=auth_headers(user_token),
        params={"keyword": credentials.username, "page": 1, "per_page": 20},
    )
    _assert_app_error(forbidden_response, 403, "AUTH_ACCESS_DENIED", "權限不足：需要管理員權限")

    admin_headers = await _admin_auth_headers(async_client)
    users = await _get_users(async_client, admin_headers, credentials.username)
    _assert_admin_user(users[0], credentials, is_active=True)

    patch_response = await async_client.patch(
        f"{_USERS}/{credentials.user_id}/status",
        headers=admin_headers,
        json={"is_active": False},
    )
    _assert_admin_user(_object_data(patch_response), credentials, is_active=False)
    updated_users = await _get_users(async_client, admin_headers, credentials.username)
    _assert_admin_user(updated_users[0], credentials, is_active=False)

    null_response = await async_client.patch(
        f"{_USERS}/{credentials.user_id}/status",
        headers=admin_headers,
        json={"is_active": None},
    )
    _assert_validation_error(null_response, location="body", field="is_active")


async def test_admin_user_status_given_regular_user_will_reject_patch_and_keep_target_unchanged(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """一般 User 對 PATCH /admin/users/{id}/status 得 403，目標 User 狀態不變。"""
    actor = await api_user_factory.create()
    target = await api_user_factory.create()
    actor_headers = auth_headers(await async_login(async_client, actor))

    response = await async_client.patch(
        f"{_USERS}/{target.user_id}/status",
        headers=actor_headers,
        json={"is_active": False},
    )

    _assert_app_error(response, 403, "AUTH_ACCESS_DENIED", "權限不足：需要管理員權限")
    users = await _get_users(async_client, await _admin_auth_headers(async_client), target.username)
    _assert_admin_user(users[0], target, is_active=True)


async def test_admin_users_given_nickname_keyword_will_match_profile_nickname(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """Admin User list：keyword 應比對 Profile 暱稱。"""
    nickname = f"暱稱搜尋{uuid4().hex[:8]}"
    credentials = await api_user_factory.create(nickname=nickname)
    admin_headers = await _admin_auth_headers(async_client)

    users = await _get_users(async_client, admin_headers, nickname[2:])

    assert users[0].get("id") == credentials.user_id
    profile = users[0].get("profile")
    assert isinstance(profile, dict)
    assert profile.get("nickname") == nickname


async def test_admin_users_given_deactivated_user_will_reject_pre_deactivation_access_token(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    user_token = await async_login(async_client, credentials)
    before_response = await async_client.get(_USERS_ME, headers=auth_headers(user_token))
    assert before_response.status_code == 200

    admin_headers = await _admin_auth_headers(async_client)
    patch_response = await async_client.patch(
        f"{_USERS}/{credentials.user_id}/status",
        headers=admin_headers,
        json={"is_active": False},
    )
    _assert_admin_user(_object_data(patch_response), credentials, is_active=False)

    after_response = await async_client.get(_USERS_ME, headers=auth_headers(user_token))
    _assert_app_error(after_response, 401, "AUTH_TOKEN_EXPIRED", "權限已變更，請重新換證")


async def test_admin_users_given_reactivated_user_will_restore_every_unexpired_refresh(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """停用再啟用：未過期的 refresh 都可恢復；停用期間的嘗試在佔用 JTI 前被拒絕、不會消耗。"""
    credentials = await api_user_factory.create()
    unused_refresh = await _login_refresh_token(async_client, credentials)
    attempted_refresh = await _login_refresh_token(async_client, credentials)
    admin_headers = await _admin_auth_headers(async_client)

    await _patch_user_active(async_client, admin_headers, credentials.user_id, is_active=False)
    during_disabled = await _refresh_with(async_client, attempted_refresh)
    assert during_disabled.status_code == 401
    await _patch_user_active(async_client, admin_headers, credentials.user_id, is_active=True)

    assert (await _refresh_with(async_client, unused_refresh)).status_code == 200
    assert (await _refresh_with(async_client, attempted_refresh)).status_code == 200


async def test_admin_module_catalog_given_bootstrap_module_will_reject_create_update_and_delete(
    async_client: AsyncClient,
) -> None:
    headers = await _admin_auth_headers(async_client)
    module_code = ModuleCode.DIET_LOG
    module = await _get_module(async_client, headers, module_code)
    module_id = _required_int(module, "id")

    create_response = await async_client.post(
        _MODULES,
        headers=headers,
        json={"code": module_code, "name": "API 測試模組", "description": None},
    )
    assert create_response.status_code == 405
    assert create_response.json() == {"detail": "Method Not Allowed"}

    patch_response = await async_client.patch(
        f"{_MODULES}{module_id}",
        headers=headers,
        json={"name": "API 測試模組 v2", "is_active": False},
    )
    _assert_module(_object_data(patch_response), module_id, module_code, "API 測試模組 v2", False)
    updated_module = await _get_module(async_client, headers, module_code)
    _assert_module(updated_module, module_id, module_code, "API 測試模組 v2", False)

    for null_field in ("name", "is_active"):
        null_response = await async_client.patch(
            f"{_MODULES}{module_id}",
            headers=headers,
            json={null_field: None},
        )
        _assert_validation_error(null_response, location="body", field=null_field)
    unchanged_module = await _get_module(async_client, headers, module_code)
    _assert_module(unchanged_module, module_id, module_code, "API 測試模組 v2", False)

    missing_patch = await async_client.patch(
        f"{_MODULES}999999",
        headers=headers,
        json={"name": "nope"},
    )
    _assert_app_error(missing_patch, 404, "RES_NOT_FOUND", "找不到該模組")

    # 模組清單由 ModuleCode 固定，不提供刪除；停用改用 is_active
    delete_response = await async_client.delete(f"{_MODULES}{module_id}", headers=headers)
    assert delete_response.status_code == 405
    assert any(item["code"] == module_code.value for item in await _get_modules(async_client, headers))


async def test_admin_module_disable_given_granted_user_will_block_until_reenabled(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """停用模組後已授權使用者回 503 MODULE_UNAVAILABLE、Admin 不受限；重新啟用後恢復，授權不需重發。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_auth_headers(async_client)
    module_id = _required_int(await _get_module(async_client, admin_headers, ModuleCode.NOTE), "id")
    notes_url = f"{settings.API_V1_STR}/notes/"

    await _patch_module_active(async_client, admin_headers, module_id, is_active=False)
    blocked = await async_client.get(notes_url, headers=user_headers)
    _assert_app_error(blocked, 503, "MODULE_UNAVAILABLE", "此模組維護中，請稍後再試")
    admin_response = await async_client.get(notes_url, headers=admin_headers)
    assert admin_response.status_code == 200

    await _patch_module_active(async_client, admin_headers, module_id, is_active=True)
    restored = await async_client.get(notes_url, headers=user_headers)
    assert restored.status_code == 200


async def test_admin_module_enable_given_redis_srem_failure_will_return_503_and_recover_on_retry(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """啟用時 SREM 失敗回 503；DB 已啟用但停用集合保留（fail-closed），重送後恢復。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = await _admin_auth_headers(async_client)
    module_id = _required_int(await _get_module(async_client, admin_headers, ModuleCode.NOTE), "id")
    notes_url = f"{settings.API_V1_STR}/notes/"
    await _patch_module_active(async_client, admin_headers, module_id, is_active=False)

    with monkeypatch.context() as patch:
        patch.setattr("redis.asyncio.Redis.srem", AsyncMock(side_effect=RedisError("srem down")))
        failed = await async_client.patch(f"{_MODULES}{module_id}", headers=admin_headers, json={"is_active": True})
        still_blocked = await async_client.get(notes_url, headers=user_headers)

    _assert_app_error(failed, 503, "SYS_REDIS_UNAVAILABLE", "服務狀態暫時無法確認，請稍後再試")
    _assert_app_error(still_blocked, 503, "MODULE_UNAVAILABLE", "此模組維護中，請稍後再試")
    persisted = await _get_module(async_client, admin_headers, ModuleCode.NOTE)
    assert persisted["is_active"] is True

    await _patch_module_active(async_client, admin_headers, module_id, is_active=True)
    assert (await async_client.get(notes_url, headers=user_headers)).status_code == 200


async def test_admin_access_logs_given_mixed_statuses_will_filter_by_keyword_and_status(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    headers = await _admin_auth_headers(async_client)
    active_code = ModuleCode.NOTE
    revoked_code = ModuleCode.FILES

    await _grant_access(async_client, headers, credentials, active_code)
    active_logs = await _get_access_logs(
        async_client,
        headers,
        expected_total=1,
        keyword=credentials.username,
        status=ModuleAccessStatus.ACTIVE,
    )
    _assert_access_set(active_logs, credentials, {active_code: ModuleAccessStatus.ACTIVE})

    await _grant_access(async_client, headers, credentials, revoked_code)
    records = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_access_set(
        records,
        credentials,
        {active_code: ModuleAccessStatus.ACTIVE, revoked_code: ModuleAccessStatus.ACTIVE},
    )
    await _revoke_access(async_client, headers, credentials, revoked_code)
    revoked_logs = await _get_access_logs(
        async_client,
        headers,
        expected_total=1,
        keyword=credentials.username,
        status=ModuleAccessStatus.REVOKED,
    )
    _assert_access_set(revoked_logs, credentials, {revoked_code: ModuleAccessStatus.REVOKED})


async def test_admin_user_modules_given_pending_rejected_and_active_will_transition_each_status(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    pending_code = ModuleCode.BODY_METRIC
    rejected_code = ModuleCode.WORKOUT_LOG
    active_code = ModuleCode.NOTE
    credentials = await api_user_factory.create(
        module_accesses={
            pending_code: ModuleAccessStatus.PENDING,
            rejected_code: ModuleAccessStatus.REJECTED,
            active_code: ModuleAccessStatus.ACTIVE,
        }
    )
    headers = await _admin_auth_headers(async_client)
    initial = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_access_set(
        initial,
        credentials,
        {
            pending_code: ModuleAccessStatus.PENDING,
            rejected_code: ModuleAccessStatus.REJECTED,
            active_code: ModuleAccessStatus.ACTIVE,
        },
    )

    await _grant_access(async_client, headers, credentials, pending_code)
    after_pending = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_record_status(after_pending, credentials, pending_code, ModuleAccessStatus.ACTIVE)
    await _grant_access(async_client, headers, credentials, rejected_code)
    after_rejected = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_record_status(after_rejected, credentials, rejected_code, ModuleAccessStatus.ACTIVE)
    await _revoke_access(async_client, headers, credentials, active_code)
    after_revoke = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_record_status(after_revoke, credentials, active_code, ModuleAccessStatus.REVOKED)


async def test_admin_module_access_given_pending_will_reject_and_allow_reapplication(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create()
    user_headers = auth_headers(await async_login(async_client, credentials))
    headers = await _admin_auth_headers(async_client)
    module_code = ModuleCode.FOOD_LIB
    apply_url = f"{settings.API_V1_STR}/users/modules/{module_code.value}/apply"
    applied = _object_data(await async_client.post(apply_url, headers=user_headers))
    assert applied == {"status": "pending", "detail": "申請已送出"}

    rejected = await _reject_access(async_client, headers, credentials, module_code)
    assert await _get_user_accesses(async_client, headers, credentials.user_id) == [rejected]
    logs = await _get_access_logs(
        async_client, headers, expected_total=1, keyword=credentials.username, status=ModuleAccessStatus.REJECTED
    )
    assert logs == [rejected]
    assert await _reject_access(async_client, headers, credentials, module_code) == rejected
    assert (await async_client.get(_USERS_ME, headers=user_headers)).status_code == 200

    reapplied = _object_data(await async_client.post(apply_url, headers=user_headers))
    assert reapplied == {"status": "pending", "detail": "已重新送出申請"}
    records = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_access_set(records, credentials, {module_code: ModuleAccessStatus.PENDING})
    assert records[0]["id"] == rejected["id"]


async def test_admin_module_access_grant_bulk_given_rejected_application_will_activate_and_invalidate_token(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_accesses={ModuleCode.FOOD_LIB: ModuleAccessStatus.PENDING})
    user_headers = auth_headers(await async_login(async_client, credentials))
    headers = await _admin_auth_headers(async_client)
    rejected = await _reject_access(async_client, headers, credentials, ModuleCode.FOOD_LIB)

    response = await async_client.post(
        f"{_MODULES}grant-bulk",
        headers=headers,
        json={"module_code": ModuleCode.FOOD_LIB.value, "user_ids": [credentials.user_id]},
    )

    assert _object_data(response) == {
        "granted_count": 1,
        "already_active_count": 0,
        "failed_count": 0,
        "total_user_count": 1,
    }
    records = await _get_user_accesses(async_client, headers, credentials.user_id)
    _assert_access_set(records, credentials, {ModuleCode.FOOD_LIB: ModuleAccessStatus.ACTIVE})
    assert records[0]["id"] == rejected["id"]
    stale_response = await async_client.get(_USERS_ME, headers=user_headers)
    _assert_app_error(stale_response, 401, "AUTH_TOKEN_EXPIRED", "權限已變更，請重新換證")


async def test_admin_module_access_grant_bulk_given_admin_will_grant_all_targets(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """grant-bulk 對多個指定使用者一次開通同一模組，且都能在各自的存取清單中看到 ACTIVE。"""
    module_code = ModuleCode.FOOD_LIB
    user_a = await api_user_factory.create()
    user_b = await api_user_factory.create()
    headers = await _admin_auth_headers(async_client)

    response = await async_client.post(
        f"{_MODULES}grant-bulk",
        headers=headers,
        json={"module_code": module_code.value, "user_ids": [user_a.user_id, user_b.user_id]},
    )

    result = _object_data(response)
    assert result["granted_count"] == 2
    assert result["already_active_count"] == 0
    assert result["failed_count"] == 0
    assert result["total_user_count"] == 2
    records_a = await _get_user_accesses(async_client, headers, user_a.user_id)
    _assert_access_set(records_a, user_a, {module_code: ModuleAccessStatus.ACTIVE})
    records_b = await _get_user_accesses(async_client, headers, user_b.user_id)
    _assert_access_set(records_b, user_b, {module_code: ModuleAccessStatus.ACTIVE})


async def test_admin_module_access_grant_bulk_given_regular_user_will_be_forbidden(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """非管理員呼叫 grant-bulk 應得 403，比照既有 users 路由的守門驗證方式。"""
    credentials = await api_user_factory.create()
    user_token = await async_login(async_client, credentials)

    response = await async_client.post(
        f"{_MODULES}grant-bulk",
        headers=auth_headers(user_token),
        json={"module_code": ModuleCode.FOOD_LIB.value, "user_ids": [credentials.user_id]},
    )

    _assert_app_error(response, 403, "AUTH_ACCESS_DENIED", "權限不足：需要管理員權限")


async def test_admin_revoke_given_existing_access_token_will_expire_it_and_drop_module_claim(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """撤銷後舊 access token 立即 401 AUTH_TOKEN_EXPIRED；重新登入的 token 不含該模組，guarded route 拒絕。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    old_headers = auth_headers(await async_login(async_client, credentials))
    notes_url = f"{settings.API_V1_STR}/notes/"
    assert (await async_client.get(notes_url, headers=old_headers)).status_code == 200

    await _revoke_access(async_client, await _admin_auth_headers(async_client), credentials, ModuleCode.NOTE)

    expired = await async_client.get(notes_url, headers=old_headers)
    _assert_app_error(expired, 401, "AUTH_TOKEN_EXPIRED", "權限已變更，請重新換證")
    new_headers = auth_headers(await async_login(async_client, credentials))
    assert (await async_client.get(notes_url, headers=new_headers)).status_code == 403


async def test_admin_note_list_given_admin_without_note_grant_will_bypass_module_guard(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """bootstrap Admin 沒有 NOTE grant，仍可通過 Module guard，且只取得自己的 owner-scoped 清單。"""
    notes_url = f"{settings.API_V1_STR}/notes/"
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    other_headers = auth_headers(await async_login(async_client, other))
    foreign = await async_client.post(
        notes_url,
        headers=other_headers,
        json={"title": "他人私有筆記", "content": "foreign", "tags": [], "visibility": "private"},
    )
    foreign_id = _object_data(foreign)["id"]
    admin_headers = await _admin_auth_headers(async_client)
    own = await async_client.post(
        notes_url,
        headers=admin_headers,
        json={"title": "管理員自己的筆記", "content": "own", "tags": [], "visibility": "private"},
    )
    own_id = _object_data(own)["id"]

    response = await async_client.get(notes_url, headers=admin_headers)

    items = _page_items(response, expected_total=1)
    assert [item["id"] for item in items] == [own_id]
    assert foreign_id != own_id
    assert "他人私有筆記" not in response.text


async def test_admin_user_status_given_admin_role_assignment_or_self_demotion_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """不可把一般 User 升為 Admin，也不可把唯一 Admin 降為 User；拒絕後角色不變。"""
    credentials = await api_user_factory.create()
    headers = await _admin_auth_headers(async_client)
    roles = await _get_roles(async_client, headers)
    admin_role_id = _required_int(_role_by_name(roles, RoleName.ADMIN), "id")
    user_role_id = _required_int(_role_by_name(roles, RoleName.USER), "id")
    admin_id = _required_int(_object_data(await async_client.get(_USERS_ME, headers=headers)), "id")

    promote = await async_client.patch(
        f"{_USERS}/{credentials.user_id}/status", headers=headers, json={"role_id": admin_role_id}
    )
    demote = await async_client.patch(f"{_USERS}/{admin_id}/status", headers=headers, json={"role_id": user_role_id})

    _assert_app_error(promote, 400, "BIZ_RULE_VIOLATION", "admin 為唯一最高權限者，不可指派給其他使用者")
    _assert_app_error(demote, 400, "BIZ_RULE_VIOLATION", "不可停權或降權唯一的管理員")
    users = await _get_users(async_client, headers, credentials.username)
    assert users[0]["role_name"] == RoleName.USER.value


async def test_admin_user_modules_given_empty_or_missing_user_will_distinguish_200_and_404(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """存在但沒有授權的 User 回 200 空陣列；不存在的 User 回 404；OpenAPI 宣告對應狀態碼。"""
    credentials = await api_user_factory.create()
    headers = await _admin_auth_headers(async_client)

    empty = await _get_user_accesses(async_client, headers, credentials.user_id)
    missing = await async_client.get(f"{_MODULES}users/999999/modules", headers=headers)

    assert empty == []
    _assert_app_error(missing, 404, "RES_NOT_FOUND", "使用者不存在")
    schema = (await async_client.get("/openapi.json")).json()
    responses = schema["paths"][f"{_MODULES}users/{{user_id}}/modules"]["get"]["responses"]
    assert {"200", "401", "403", "404", "422"}.issubset(responses)


async def test_admin_roles_given_builtin_name_create_will_conflict_and_document_responses(
    async_client: AsyncClient,
) -> None:
    """以 bootstrap 已存在的 user 建立角色回 409；OpenAPI 宣告 401／403／409／422。"""
    headers = await _admin_auth_headers(async_client)

    response = await async_client.post(
        f"{_ROLES}/",
        headers=headers,
        json={"name": RoleName.USER.value, "display_name": "重複", "permissions": [], "is_default": False},
    )

    _assert_app_error(response, 409, "RES_CONFLICT", "角色代碼 user 已存在")
    schema = (await async_client.get("/openapi.json")).json()
    responses = schema["paths"][f"{_ROLES}/"]["post"]["responses"]
    assert {"200", "401", "403", "409", "422"}.issubset(responses)


async def _admin_auth_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)


async def _get_roles(client: AsyncClient, headers: Mapping[str, str]) -> list[dict[str, object]]:
    response = await client.get(f"{_ROLES}/", headers=headers)
    return _object_list(_success_data(response))


async def _get_modules(client: AsyncClient, headers: Mapping[str, str]) -> list[dict[str, object]]:
    response = await client.get(_MODULES, headers=headers)
    return _object_list(_success_data(response))


async def _patch_module_active(
    client: AsyncClient,
    headers: Mapping[str, str],
    module_id: int,
    *,
    is_active: bool,
) -> None:
    response = await client.patch(f"{_MODULES}{module_id}", headers=headers, json={"is_active": is_active})
    assert _object_data(response)["is_active"] is is_active


async def _login_refresh_token(client: AsyncClient, credentials: ApiUserCredentials) -> str:
    await async_cookie_login(client, username=credentials.username, password=credentials.password)
    refresh_token = client.cookies.get("refresh_token")
    client.cookies.clear()
    assert refresh_token
    return refresh_token


async def _refresh_with(client: AsyncClient, refresh_token: str) -> Response:
    response = await client.post("/v1/auth/refresh", headers={"Cookie": f"refresh_token={refresh_token}"})
    client.cookies.clear()
    return response


async def _patch_user_active(
    client: AsyncClient,
    headers: Mapping[str, str],
    user_id: int,
    *,
    is_active: bool,
) -> None:
    response = await client.patch(f"{_USERS}/{user_id}/status", headers=headers, json={"is_active": is_active})
    assert _object_data(response)["is_active"] is is_active


async def _get_module(
    client: AsyncClient,
    headers: Mapping[str, str],
    module_code: ModuleCode,
) -> dict[str, object]:
    modules = await _get_modules(client, headers)
    matches = [module for module in modules if module.get("code") == module_code.value]
    assert len(matches) == 1
    return matches[0]


async def _get_user_accesses(
    client: AsyncClient,
    headers: Mapping[str, str],
    user_id: int,
) -> list[dict[str, object]]:
    response = await client.get(f"{_MODULES}users/{user_id}/modules", headers=headers)
    return _object_list(_success_data(response))


async def _grant_access(
    client: AsyncClient,
    headers: Mapping[str, str],
    credentials: ApiUserCredentials,
    module_code: ModuleCode,
) -> dict[str, object]:
    response = await client.post(
        f"{_MODULES}users/{credentials.user_id}/modules/grant",
        headers=headers,
        json={"module_code": module_code.value},
    )
    record = _object_data(response)
    _assert_access_record(record, credentials, module_code, ModuleAccessStatus.ACTIVE)
    return record


async def _revoke_access(
    client: AsyncClient,
    headers: Mapping[str, str],
    credentials: ApiUserCredentials,
    module_code: ModuleCode,
) -> dict[str, object]:
    response = await client.post(
        f"{_MODULES}users/{credentials.user_id}/modules/revoke",
        headers=headers,
        json={"module_code": module_code.value},
    )
    record = _object_data(response)
    _assert_access_record(record, credentials, module_code, ModuleAccessStatus.REVOKED)
    return record


async def _reject_access(
    client: AsyncClient,
    headers: Mapping[str, str],
    credentials: ApiUserCredentials,
    module_code: ModuleCode,
) -> dict[str, object]:
    response = await client.post(
        f"{_MODULES}users/{credentials.user_id}/modules/revoke",
        headers=headers,
        json={"module_code": module_code.value},
    )
    record = _object_data(response)
    assert record["status"] == ModuleAccessStatus.REJECTED.value
    assert record["admin_note"] == "管理員拒絕申請"
    assert record["user_id"] == credentials.user_id
    assert record["module_code"] == module_code.value
    return record


async def _get_access_logs(
    client: AsyncClient,
    headers: Mapping[str, str],
    *,
    expected_total: int,
    keyword: str | None = None,
    module_code: ModuleCode | None = None,
    status: ModuleAccessStatus | None = None,
) -> list[dict[str, object]]:
    params: dict[str, str | int] = {"page": 1, "per_page": 20}
    if keyword is not None:
        params["keyword"] = keyword
    if module_code is not None:
        params["module_code"] = module_code.value
    if status is not None:
        params["status"] = status.value
    response = await client.get(f"{_MODULES}access-logs", headers=headers, params=params)
    return _page_items(response, expected_total=expected_total)


async def _get_users(
    client: AsyncClient,
    headers: Mapping[str, str],
    keyword: str,
) -> list[dict[str, object]]:
    response = await client.get(
        f"{_USERS}/",
        headers=headers,
        params={"keyword": keyword, "page": 1, "per_page": 20},
    )
    return _page_items(response, expected_total=1)


def _assert_role(
    role: Mapping[str, object],
    name: RoleName,
    display_name: str,
    is_default: bool,
) -> None:
    expected_permissions = ["all"] if name is RoleName.ADMIN else []
    assert set(role) == {"id", "name", "display_name", "permissions", "is_default"}
    assert isinstance(role.get("id"), int)
    assert role.get("name") == name.value
    assert role.get("display_name") == display_name
    assert role.get("permissions") == expected_permissions
    assert role.get("is_default") is is_default


def _assert_module(
    module: Mapping[str, object],
    module_id: int,
    code: ModuleCode,
    name: str,
    is_active: bool,
) -> None:
    assert set(module) == {"id", "code", "name", "description", "is_active"}
    assert module.get("id") == module_id
    assert module.get("code") == code.value
    assert module.get("name") == name
    assert isinstance(module.get("description"), str)
    assert module.get("is_active") is is_active


def _assert_access_record(
    record: Mapping[str, object],
    credentials: ApiUserCredentials,
    module_code: ModuleCode,
    status: ModuleAccessStatus,
    module_id: int | None = None,
) -> None:
    assert set(record) == {
        "id",
        "user_id",
        "module_id",
        "status",
        "admin_note",
        "created_at",
        "updated_at",
        "module_code",
        "module_name",
        "username",
        "email",
    }
    assert isinstance(record.get("id"), int)
    assert record.get("user_id") == credentials.user_id
    if module_id is None:
        assert isinstance(record.get("module_id"), int)
    else:
        assert record.get("module_id") == module_id
    assert record.get("module_code") == module_code.value
    assert record.get("module_name") == MODULE_CATALOG[module_code]["name"]
    assert record.get("username") == credentials.username
    assert record.get("email") == credentials.email
    assert record.get("status") == status.value
    expected_note = "管理員手動撤銷" if status is ModuleAccessStatus.REVOKED else None
    assert record.get("admin_note") == expected_note
    assert isinstance(record.get("created_at"), str)
    assert isinstance(record.get("updated_at"), str)


def _assert_access_set(
    records: list[dict[str, object]],
    credentials: ApiUserCredentials,
    expected: Mapping[ModuleCode, ModuleAccessStatus],
) -> None:
    indexed = {_record_module_code(record): record for record in records}
    assert set(indexed) == set(expected)
    assert len(records) == len(expected)
    for module_code, status in expected.items():
        _assert_access_record(indexed[module_code], credentials, module_code, status)


def _assert_record_status(
    records: list[dict[str, object]],
    credentials: ApiUserCredentials,
    module_code: ModuleCode,
    status: ModuleAccessStatus,
) -> None:
    indexed = {_record_module_code(record): record for record in records}
    assert set(indexed) == {ModuleCode.BODY_METRIC, ModuleCode.WORKOUT_LOG, ModuleCode.NOTE}
    _assert_access_record(indexed[module_code], credentials, module_code, status)


def _assert_admin_user(
    user: Mapping[str, object],
    credentials: ApiUserCredentials,
    *,
    is_active: bool,
) -> None:
    assert set(user) == {
        "id",
        "user_uuid",
        "username",
        "email",
        "is_active",
        "created_at",
        "role_id",
        "role_name",
        "profile",
        "module_access",
    }
    assert user.get("id") == credentials.user_id
    assert isinstance(user.get("user_uuid"), str)
    assert user.get("username") == credentials.username
    assert user.get("email") == credentials.email
    assert user.get("is_active") is is_active
    assert isinstance(user.get("created_at"), str)
    assert isinstance(user.get("role_id"), int)
    assert user.get("role_name") == RoleName.USER.value
    assert user.get("profile") is None
    assert user.get("module_access") == []


def _role_by_name(roles: list[dict[str, object]], name: RoleName) -> dict[str, object]:
    matches = [role for role in roles if role.get("name") == name.value]
    assert len(matches) == 1
    return matches[0]


def _record_module_code(record: Mapping[str, object]) -> ModuleCode:
    return ModuleCode(_required_str(record, "module_code"))


def _object_data(response: Response) -> dict[str, object]:
    data = _success_data(response)
    assert isinstance(data, dict)
    assert all(isinstance(key, str) for key in data)
    return cast(dict[str, object], data)


def _success_data(response: Response) -> object:
    assert response.status_code == 200
    body = _json_object(response)
    data = body.get("data")
    assert body == {"result": True, "code": "SUCCESS", "message": "Success", "data": data}
    return data


def _page_items(response: Response, *, expected_total: int) -> list[dict[str, object]]:
    data = _success_data(response)
    assert isinstance(data, dict)
    items = _object_list(data.get("items"))
    expected_pages = 0 if expected_total == 0 else 1
    assert data == {
        "items": items,
        "total": expected_total,
        "page": 1,
        "per_page": 20,
        "total_pages": expected_pages,
    }
    return items


def _object_list(value: object) -> list[dict[str, object]]:
    assert isinstance(value, list)
    assert all(isinstance(item, dict) for item in value)
    return cast(list[dict[str, object]], value)


def _json_object(response: Response) -> dict[str, object]:
    body: object = response.json()
    assert isinstance(body, dict)
    assert all(isinstance(key, str) for key in body)
    return cast(dict[str, object], body)


def _assert_app_error(response: Response, status_code: int, code: str, message: str) -> None:
    assert response.status_code == status_code
    assert _json_object(response) == {
        "result": False,
        "code": code,
        "message": message,
        "data": None,
    }


def _assert_validation_error(response: Response, *, location: str, field: str) -> None:
    assert response.status_code == 422
    body = _json_object(response)
    data = body.get("data")
    message = body.get("message")
    assert isinstance(data, list) and data
    assert isinstance(message, str) and message.startswith(f"參數驗證失敗: {location}:")
    assert field in message
    assert body == {
        "result": False,
        "code": "VALIDATION_ERROR",
        "message": message,
        "data": data,
    }


def _required_int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    assert isinstance(value, int)
    return value


def _required_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    assert isinstance(value, str)
    assert value
    return value


async def test_admin_module_access_grant_bulk_given_missing_and_duplicate_ids_will_count_missing_as_failed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """不存在的 id 計入 failed_count；重複 id 去重，total_user_count 為去重後的請求數。"""
    module_code = ModuleCode.FOOD_LIB
    user = await api_user_factory.create()
    headers = await _admin_auth_headers(async_client)
    missing_id = 2_000_000_000

    response = await async_client.post(
        f"{_MODULES}grant-bulk",
        headers=headers,
        json={"module_code": module_code.value, "user_ids": [user.user_id, user.user_id, missing_id]},
    )

    assert _object_data(response) == {
        "granted_count": 1,
        "already_active_count": 0,
        "failed_count": 1,
        "total_user_count": 2,
    }
    records = await _get_user_accesses(async_client, headers, user.user_id)
    _assert_access_set(records, user, {module_code: ModuleAccessStatus.ACTIVE})
