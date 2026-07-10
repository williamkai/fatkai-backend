from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.factory import create_app
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.features.user.repositories import UserRepository, UserRoleRepository
from app.models import SystemModule, UserModuleAccess
from app.shared.constants import ModuleCode, RoleName
from app.shared.security import hash_password


def _auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


def _dispose_engine() -> None:
    """在切換 asyncio event loop 前同步清除連線池，避免 asyncpg 跨 loop 錯誤。"""
    engine.sync_engine.dispose()


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _drop_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _prepare_admin_db() -> None:
    """建立 schema、種入角色/超管，再清理 asyncpg 連線池。"""
    await _create_schema()
    await _seed_roles_and_admin()
    await engine.dispose()


async def _prepare_admin_db_and_user(
    *,
    username: str,
    email: str,
    password: str,
) -> int:
    """建立 schema、種入角色/超管與一般使用者，回傳 user_id。"""
    await _create_schema()
    await _seed_roles_and_admin()
    user_id = await _create_active_user(username=username, email=email, password=password)
    await engine.dispose()
    return user_id


async def _seed_roles_and_admin() -> None:
    async with AsyncSessionLocal() as session:
        role_repo = UserRoleRepository(session)
        admin_role = await role_repo.get_by_name("admin")
        if not admin_role:
            admin_role = await role_repo.create(
                {
                    "name": "admin",
                    "display_name": "超級管理員",
                    "permissions": ["all"],
                    "is_default": False,
                }
            )

        user_role = await role_repo.get_by_name("user")
        if not user_role:
            user_role = await role_repo.create(
                {
                    "name": "user",
                    "display_name": "一般會員",
                    "permissions": [],
                    "is_default": True,
                }
            )

        user_repo = UserRepository(session)
        admin_email = settings.PROJECT.init_admin.email
        admin_exists = await user_repo.get_by_email(admin_email)
        if not admin_exists:
            await user_repo.create(
                {
                    "username": settings.PROJECT.init_admin.username,
                    "email": admin_email,
                    "password_hash": hash_password(settings.PROJECT.init_admin.password),
                    "is_active": True,
                    "role_id": admin_role.id,
                }
            )

        await session.commit()


async def _create_active_user(*, username: str, email: str, password: str) -> int:
    async with AsyncSessionLocal() as session:
        role_repo = UserRoleRepository(session)
        user_role = await role_repo.get_by_name("user")
        assert user_role is not None

        user_repo = UserRepository(session)
        user = await user_repo.create(
            {
                "user_uuid": uuid4(),
                "username": username,
                "email": email,
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )
        await session.commit()
        return user.id


async def _prepare_admin_db_and_user_with_module_accesses(
    *,
    username: str,
    email: str,
    password: str,
    module_access_statuses: list[dict[str, str]],
) -> int:
    """建立 schema/seed user，並直接插入 module access（含 pending/rejected）。"""
    await _create_schema()
    await _seed_roles_and_admin()
    user_id = await _create_active_user(username=username, email=email, password=password)

    async with AsyncSessionLocal() as session:
        for spec in module_access_statuses:
            module = SystemModule(
                code=spec["code"],
                name=spec.get("name", spec["code"]),
                description=spec.get("description"),
                is_active=True,
            )
            session.add(module)
            await session.flush()

            session.add(
                UserModuleAccess(
                    user_id=user_id,
                    module_id=module.id,
                    status=spec["status"],
                )
            )

        await session.commit()

    await engine.dispose()
    return user_id


def _login_as_admin(client: TestClient) -> str:
    login_resp = client.post(
        f"{settings.API_V1_STR}/auth/login",
        json={
            "username": settings.PROJECT.init_admin.username,
            "password": settings.PROJECT.init_admin.password,
            "turnstile_token": "dummy",
        },
    )
    assert login_resp.status_code == 200
    payload = login_resp.json()
    assert payload["result"] is True
    return payload["data"]["access_token"]


def _override_email_sender_if_needed(app) -> None:
    # 管理端流程不觸發寄信，無需 override
    pass


def _create_module_from_api(client: TestClient, auth_headers: dict[str, str], *, code: str, name: str) -> int:
    resp = client.post(
        f"{settings.API_V1_STR}/admin/modules/",
        headers=auth_headers,
        json={"code": code, "name": name, "description": None},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]["id"]


def _get_existing_module_id_by_code(client: TestClient, auth_headers: dict[str, str], *, code: str) -> int:
    """取得 bootstrap 已建立的系統模組 ID（不重複建立）。"""
    resp = client.get(f"{settings.API_V1_STR}/admin/modules/", headers=auth_headers)
    assert resp.status_code == 200
    modules = resp.json()["data"]
    module = next((m for m in modules if m["code"] == code), None)
    assert module is not None, f"Module {code} 不存在於 bootstrap 清單"
    return module["id"]


def test_admin_roles_http_happy_path() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        _dispose_engine()
        asyncio.run(_prepare_admin_db())
        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            access_token = _login_as_admin(client)
            headers = _auth_headers(access_token)

            create_resp = client.post(
                f"{settings.API_V1_STR}/admin/roles/",
                headers=headers,
                json={"name": "editor_api", "display_name": "API 編輯者", "permissions": [], "is_default": False},
            )
            assert create_resp.status_code == 422

            list_resp = client.get(f"{settings.API_V1_STR}/admin/roles/", headers=headers)
            assert list_resp.status_code == 200
            roles = list_resp.json()["data"]
            user_role = next((r for r in roles if r["name"] == RoleName.USER), None)
            assert user_role is not None

            patch_resp = client.patch(
                f"{settings.API_V1_STR}/admin/roles/{user_role['id']}",
                headers=headers,
                json={"display_name": "一般會員（已更新）"},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["data"]["display_name"] == "一般會員（已更新）"

            admin_role = next((r for r in roles if r["name"] == RoleName.ADMIN), None)
            assert admin_role is not None
            admin_default_resp = client.patch(
                f"{settings.API_V1_STR}/admin/roles/{admin_role['id']}",
                headers=headers,
                json={"is_default": True},
            )
            assert admin_default_resp.status_code == 400
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_admin_modules_and_module_access_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _prepare_admin_db_and_user(
                username="module_user_api",
                email="module_user_api@example.com",
                password="password123",
            )
        )

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            access_token = _login_as_admin(client)
            headers = _auth_headers(access_token)

            module_code = ModuleCode.EXERCISE_LIB
            # Bootstrap 已建立所有系統模組，直接取得現有模組 ID
            module_id = _get_existing_module_id_by_code(client, headers, code=module_code)
            assert module_id

            # grant
            grant_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/grant",
                headers=headers,
                json={"module_code": module_code},
            )
            assert grant_resp.status_code == 200
            grant_body = grant_resp.json()
            assert grant_body["result"] is True
            assert grant_body["data"]["status"] == "active"

            # get user modules
            list_resp = client.get(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules",
                headers=headers,
            )
            assert list_resp.status_code == 200
            list_body = list_resp.json()
            assert list_body["result"] is True
            assert len(list_body["data"]) == 1
            assert list_body["data"][0]["module_code"] == module_code
            assert list_body["data"][0]["status"] == "active"

            # revoke
            revoke_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/revoke",
                headers=headers,
                json={"module_code": module_code},
            )
            assert revoke_resp.status_code == 200
            revoke_body = revoke_resp.json()
            assert revoke_body["result"] is True
            assert revoke_body["data"]["status"] == "revoked"
            assert revoke_body["data"]["admin_note"] == "管理員手動撤銷"

            # search access logs（查 revoked）
            search_resp = client.get(
                f"{settings.API_V1_STR}/admin/modules/access-logs",
                headers=headers,
                params={"module_code": module_code, "status": "revoked", "page": 1, "per_page": 20},
            )
            assert search_resp.status_code == 200
            search_body = search_resp.json()
            assert search_body["result"] is True
            assert search_body["data"]["total"] >= 1
            assert len(search_body["data"]["items"]) == 1
            assert search_body["data"]["items"][0]["status"] == "revoked"
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def _login_as_user(client: TestClient, *, username: str, password: str) -> str:
    login_resp = client.post(
        f"{settings.API_V1_STR}/auth/login",
        json={"username": username, "password": password, "turnstile_token": "dummy"},
    )
    assert login_resp.status_code == 200
    payload = login_resp.json()
    assert payload["result"] is True
    return payload["data"]["access_token"]


def test_admin_users_list_and_update_status_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    username = "admin_user_api_editor"
    email = "admin_user_api_editor@example.com"
    password = "password123"

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _prepare_admin_db_and_user(
                username=username,
                email=email,
                password=password,
            )
        )

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            admin_token = _login_as_admin(client)
            admin_headers = _auth_headers(admin_token)

            # 先用一般會員驗證「非超管」無法進入管理端
            user_token = _login_as_user(client, username=username, password=password)
            unauthorized_resp = client.get(
                f"{settings.API_V1_STR}/admin/users/",
                headers=_auth_headers(user_token),
                params={"page": 1, "per_page": 20},
            )
            assert unauthorized_resp.status_code == 403
            # Clear user cookies so admin_headers bearer token takes precedence
            client.cookies.clear()

            # list
            list_resp = client.get(
                f"{settings.API_V1_STR}/admin/users/",
                headers=admin_headers,
                params={"page": 1, "per_page": 20},
            )
            assert list_resp.status_code == 200
            list_body = list_resp.json()
            assert list_body["result"] is True
            assert list_body["data"]["items"]

            # patch status
            patch_resp = client.patch(
                f"{settings.API_V1_STR}/admin/users/{user_id}/status",
                headers=admin_headers,
                json={"is_active": False},
            )
            assert patch_resp.status_code == 200
            patch_body = patch_resp.json()

            null_patch_resp = client.patch(
                f"{settings.API_V1_STR}/admin/users/{user_id}/status",
                headers=admin_headers,
                json={"is_active": None},
            )
            assert null_patch_resp.status_code == 422
            assert patch_body["result"] is True
            assert patch_body["data"]["is_active"] is False
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_admin_modules_crud_and_errors_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        _dispose_engine()
        asyncio.run(_prepare_admin_db())
        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            access_token = _login_as_admin(client)
            headers = _auth_headers(access_token)

            module_code = ModuleCode.DIET_LOG
            create_payload = {"code": module_code, "name": "API 測試模組", "description": None}

            # Bootstrap 已建立所有系統模組；直接取得現有 module_id
            module_id = _get_existing_module_id_by_code(client, headers, code=module_code)

            # conflict on duplicate code（建立已存在的模組應回 409）
            conflict_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/",
                headers=headers,
                json=create_payload,
            )
            assert conflict_resp.status_code == 409
            conflict_body = conflict_resp.json()
            assert conflict_body["result"] is False
            assert conflict_body["code"] == "RES_CONFLICT"

            # patch
            patch_resp = client.patch(
                f"{settings.API_V1_STR}/admin/modules/{module_id}",
                headers=headers,
                json={"name": "API 測試模組 v2", "is_active": False},
            )
            assert patch_resp.status_code == 200
            patch_body = patch_resp.json()
            assert patch_body["result"] is True
            assert patch_body["data"]["name"] == "API 測試模組 v2"
            assert patch_body["data"]["is_active"] is False

            # patch not found
            patch_404_resp = client.patch(
                f"{settings.API_V1_STR}/admin/modules/999999",
                headers=headers,
                json={"name": "nope"},
            )
            assert patch_404_resp.status_code == 404
            patch_404_body = patch_404_resp.json()
            assert patch_404_body["result"] is False
            assert patch_404_body["code"] == "RES_NOT_FOUND"

            # delete
            delete_resp = client.delete(f"{settings.API_V1_STR}/admin/modules/{module_id}", headers=headers)
            assert delete_resp.status_code == 200
            delete_body = delete_resp.json()
            assert delete_body["result"] is True
            assert delete_body["data"] is True

            # delete not found
            delete_404_resp = client.delete(f"{settings.API_V1_STR}/admin/modules/{module_id}", headers=headers)
            assert delete_404_resp.status_code == 404
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_admin_modules_access_logs_keyword_and_status_filter_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    username = f"module_user_api_{uuid4().hex[:8]}"
    email = f"{username}@example.com"
    password = "password123"

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _prepare_admin_db_and_user(
                username=username,
                email=email,
                password=password,
            )
        )

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            access_token = _login_as_admin(client)
            headers = _auth_headers(access_token)

            module_code_active = ModuleCode.NOTE
            module_code_revoked = ModuleCode.FILES
            # Bootstrap 已建立所有系統模組，無需再呼叫 create

            # active record
            grant_active_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/grant",
                headers=headers,
                json={"module_code": module_code_active},
            )
            assert grant_active_resp.status_code == 200

            # revoked record (grant then revoke)
            grant_revoked_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/grant",
                headers=headers,
                json={"module_code": module_code_revoked},
            )
            assert grant_revoked_resp.status_code == 200

            revoke_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/revoke",
                headers=headers,
                json={"module_code": module_code_revoked},
            )
            assert revoke_resp.status_code == 200

            # keyword + status=active
            active_logs_resp = client.get(
                f"{settings.API_V1_STR}/admin/modules/access-logs",
                headers=headers,
                params={
                    "keyword": username,
                    "status": "active",
                    "page": 1,
                    "per_page": 20,
                },
            )
            assert active_logs_resp.status_code == 200
            active_logs_body = active_logs_resp.json()
            assert active_logs_body["result"] is True
            assert len(active_logs_body["data"]["items"]) == 1
            assert active_logs_body["data"]["items"][0]["module_code"] == module_code_active
            assert active_logs_body["data"]["items"][0]["status"] == "active"

            # keyword + status=revoked
            revoked_logs_resp = client.get(
                f"{settings.API_V1_STR}/admin/modules/access-logs",
                headers=headers,
                params={
                    "keyword": username,
                    "status": "revoked",
                    "page": 1,
                    "per_page": 20,
                },
            )
            assert revoked_logs_resp.status_code == 200
            revoked_logs_body = revoked_logs_resp.json()
            assert revoked_logs_body["result"] is True
            assert len(revoked_logs_body["data"]["items"]) == 1
            assert revoked_logs_body["data"]["items"][0]["module_code"] == module_code_revoked
            assert revoked_logs_body["data"]["items"][0]["status"] == "revoked"
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_admin_user_modules_pending_rejected_transition_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    pending_username = f"pending_user_api_{uuid4().hex[:8]}"
    email = f"{pending_username}@example.com"
    password = "password123"

    pending_module_code = ModuleCode.BODY_METRIC
    rejected_module_code = ModuleCode.WORKOUT_LOG
    active_module_code = ModuleCode.NOTE

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _prepare_admin_db_and_user_with_module_accesses(
                username=pending_username,
                email=email,
                password=password,
                module_access_statuses=[
                    {"code": active_module_code, "name": "API Active 模組", "status": "active"},
                    {"code": pending_module_code, "name": "API Pending 模組", "status": "pending"},
                    {"code": rejected_module_code, "name": "API Rejected 模組", "status": "rejected"},
                ],
            )
        )

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            access_token = _login_as_admin(client)
            headers = _auth_headers(access_token)

            list_resp_1 = client.get(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules",
                headers=headers,
            )
            assert list_resp_1.status_code == 200
            list_body_1 = list_resp_1.json()
            assert list_body_1["result"] is True
            assert len(list_body_1["data"]) == 3

            statuses_1 = {item["module_code"]: item["status"] for item in list_body_1["data"]}
            assert statuses_1[pending_module_code] == "pending"
            assert statuses_1[rejected_module_code] == "rejected"
            assert statuses_1[active_module_code] == "active"

            # grant pending/rejected -> active
            grant_pending_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/grant",
                headers=headers,
                json={"module_code": pending_module_code},
            )
            assert grant_pending_resp.status_code == 200

            grant_rejected_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/grant",
                headers=headers,
                json={"module_code": rejected_module_code},
            )
            assert grant_rejected_resp.status_code == 200

            list_resp_2 = client.get(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules",
                headers=headers,
            )
            assert list_resp_2.status_code == 200
            list_body_2 = list_resp_2.json()
            assert list_body_2["result"] is True

            statuses_2 = {item["module_code"]: item["status"] for item in list_body_2["data"]}
            assert statuses_2[pending_module_code] == "active"
            assert statuses_2[rejected_module_code] == "active"

            # revoke active -> revoked
            revoke_resp = client.post(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/revoke",
                headers=headers,
                json={"module_code": active_module_code},
            )
            assert revoke_resp.status_code == 200

            list_resp_3 = client.get(
                f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules",
                headers=headers,
            )
            assert list_resp_3.status_code == 200
            list_body_3 = list_resp_3.json()
            assert list_body_3["result"] is True

            statuses_3 = {item["module_code"]: item["status"] for item in list_body_3["data"]}
            assert statuses_3[active_module_code] == "revoked"
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())
