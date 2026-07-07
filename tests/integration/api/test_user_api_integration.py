from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.features.user.repositories import UserRepository, UserRoleRepository
from app.models import SystemModule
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


async def _seed_roles_admin_user_and_food_lib_module(
    *,
    username: str,
    email: str,
    password: str,
) -> int:
    """建立 schema 後，種入 user/admin/FOOD_LIB。"""
    await _create_schema()

    async with AsyncSessionLocal() as session:
        role_repo = UserRoleRepository(session)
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

        user_repo = UserRepository(session)

        # admin user
        admin_email = settings.PROJECT.init_admin.email
        if not await user_repo.get_by_email(admin_email):
            await user_repo.create(
                {
                    "username": settings.PROJECT.init_admin.username,
                    "email": admin_email,
                    "password_hash": hash_password(settings.PROJECT.init_admin.password),
                    "is_active": True,
                    "role_id": admin_role.id,
                }
            )

        # normal user
        user_exists = await user_repo.get_by_email(email)
        if not user_exists:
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
            user_id = user.id
        else:
            user_id = user_exists.id

        # system module: FOOD_LIB (for require_module gate)
        exists_stmt = await session.execute(select(SystemModule).where(SystemModule.code == "FOOD_LIB"))
        if exists_stmt.scalars().first() is None:
            session.add(
                SystemModule(
                    code="FOOD_LIB",
                    name="飲食紀錄",
                    description="測試用 FOOD_LIB",
                    is_active=True,
                )
            )

        await session.commit()

    await engine.dispose()
    return user_id


def _login(client: TestClient, *, username: str, password: str) -> str:
    resp = client.post(
        f"{settings.API_V1_STR}/auth/login",
        json={"username": username, "password": password, "turnstile_token": "dummy"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]["access_token"]


def _login_full(client: TestClient, *, username: str, password: str) -> tuple[str, str]:
    """回傳 (access_token, refresh_token)，用於需要換證的測試流程。"""
    resp = client.post(
        f"{settings.API_V1_STR}/auth/login",
        json={"username": username, "password": password, "turnstile_token": "dummy"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]["access_token"], body["data"]["refresh_token"]


def _refresh_access_token(client: TestClient, refresh_token: str) -> str:
    """呼叫 refresh endpoint 換發新 access token（帶最新 perm_epoch）。"""
    resp = client.post(
        f"{settings.API_V1_STR}/auth/refresh",
        json={"refresh_token": refresh_token},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]["access_token"]


def _override_email_sender_if_needed(app) -> None:
    app.dependency_overrides[ResendEmailSender] = lambda: None


def _get_user_modules(client: TestClient, headers: dict[str, str]) -> list[dict[str, str]]:
    resp = client.get(f"{settings.API_V1_STR}/users/modules", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]


def _get_food_lib_item(modules: list[dict[str, str]]) -> dict[str, str]:
    return next(item for item in modules if item["code"] == "FOOD_LIB")


def _assert_food_lib_current_status(client: TestClient, headers: dict[str, str], expected_status: str) -> None:
    modules = _get_user_modules(client, headers=headers)
    food_item = _get_food_lib_item(modules)
    assert food_item["current_status"] == expected_status


def _apply_food_lib(client: TestClient, headers: dict[str, str]) -> None:
    resp = client.post(f"{settings.API_V1_STR}/users/modules/FOOD_LIB/apply", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["status"] == "pending"


def _grant_food_lib_to_user(client: TestClient, *, admin_headers: dict[str, str], user_id: int) -> None:
    resp = client.post(
        f"{settings.API_V1_STR}/admin/modules/users/{user_id}/modules/grant",
        headers=admin_headers,
        json={"module_code": "FOOD_LIB"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["status"] == "active"


def _assert_food_lib_in_me_active_modules(client: TestClient, headers: dict[str, str]) -> None:
    me_resp = client.get(f"{settings.API_V1_STR}/users/me", headers=headers)
    assert me_resp.status_code == 200
    me_body = me_resp.json()
    assert me_body["result"] is True
    assert "FOOD_LIB" in me_body["data"]["active_modules"]


def test_user_endpoints_require_auth_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _seed_roles_admin_user_and_food_lib_module(
                username="user_api_require_auth",
                email="user_api_require_auth@example.com",
                password="password123",
            )
        )

        assert user_id

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            no_auth_me_resp = client.get(f"{settings.API_V1_STR}/users/me")
            assert no_auth_me_resp.status_code == 401

            no_auth_modules_resp = client.get(f"{settings.API_V1_STR}/users/modules")
            assert no_auth_modules_resp.status_code == 401

            no_auth_apply_resp = client.post(f"{settings.API_V1_STR}/users/modules/FOOD_LIB/apply", json={})
            assert no_auth_apply_resp.status_code == 401
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_user_profile_target_weight_kg_patch_and_get_me_http() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    username = f"user_target_weight_{uuid4().hex[:8]}"
    email = f"{username}@example.com"
    password = "password123"

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _seed_roles_admin_user_and_food_lib_module(
                username=username,
                email=email,
                password=password,
            )
        )
        assert user_id is not None

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            token = _login(client, username=username, password=password)
            headers = _auth_headers(token)

            patch_resp = client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=headers,
                json={"target_weight_kg": 72.5},
            )
            assert patch_resp.status_code == 200
            patch_body = patch_resp.json()
            assert patch_body["result"] is True
            assert patch_body["data"]["profile"]["target_weight_kg"] == 72.5

            me_resp = client.get(f"{settings.API_V1_STR}/users/me", headers=headers)
            assert me_resp.status_code == 200
            me_body = me_resp.json()
            assert me_body["data"]["profile"]["target_weight_kg"] == 72.5

            invalid_resp = client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=headers,
                json={"target_weight_kg": 10},
            )
            assert invalid_resp.status_code == 422

            clear_resp = client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=headers,
                json={"target_weight_kg": None},
            )
            assert clear_resp.status_code == 200
            assert clear_resp.json()["data"]["profile"]["target_weight_kg"] is None

            me_after_clear = client.get(f"{settings.API_V1_STR}/users/me", headers=headers)
            assert me_after_clear.json()["data"]["profile"]["target_weight_kg"] is None
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_user_profile_preferences_patch_and_get_me_http() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    username = f"user_prefs_{uuid4().hex[:8]}"
    email = f"{username}@example.com"
    password = "password123"

    try:
        _dispose_engine()
        user_id = asyncio.run(
            _seed_roles_admin_user_and_food_lib_module(
                username=username,
                email=email,
                password=password,
            )
        )
        assert user_id is not None

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            token = _login(client, username=username, password=password)
            headers = _auth_headers(token)

            patch_resp = client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=headers,
                json={
                    "preferences": {
                        "diet_log": {"search_keywords": ["全家", "雞胸肉"]},
                    }
                },
            )
            assert patch_resp.status_code == 200
            patch_body = patch_resp.json()
            assert patch_body["result"] is True
            keywords = patch_body["data"]["profile"]["preferences"]["diet_log"]["search_keywords"]
            assert keywords == ["全家", "雞胸肉"]

            me_resp = client.get(f"{settings.API_V1_STR}/users/me", headers=headers)
            assert me_resp.status_code == 200
            me_keywords = me_resp.json()["data"]["profile"]["preferences"]["diet_log"]["search_keywords"]
            assert me_keywords == ["全家", "雞胸肉"]

            nickname_resp = client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=headers,
                json={"nickname": "測試暱稱"},
            )
            assert nickname_resp.status_code == 200
            assert nickname_resp.json()["data"]["profile"]["nickname"] == "測試暱稱"
            assert nickname_resp.json()["data"]["profile"]["preferences"]["diet_log"]["search_keywords"] == [
                "全家",
                "雞胸肉",
            ]

            invalid_resp = client.patch(
                f"{settings.API_V1_STR}/users/me",
                headers=headers,
                json={"preferences": {"diet_log": {"search_keywords": [f"k{i}" for i in range(13)]}}},
            )
            assert invalid_resp.status_code == 422
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())


def test_user_apply_food_lib_and_admin_grant_flow_http() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    username = f"user_apply_food_{uuid4().hex[:8]}"
    email = f"{username}@example.com"
    password = "password123"

    user_id: int | None = None
    try:
        _dispose_engine()
        user_id = asyncio.run(
            _seed_roles_admin_user_and_food_lib_module(
                username=username,
                email=email,
                password=password,
            )
        )
        assert user_id is not None

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            user_token, user_refresh_token = _login_full(client, username=username, password=password)
            user_headers = _auth_headers(user_token)

            # 1) 未申請前應是 none
            _assert_food_lib_current_status(client, headers=user_headers, expected_status="none")

            # 2) 送出申請 -> pending
            _apply_food_lib(client, headers=user_headers)
            _assert_food_lib_current_status(client, headers=user_headers, expected_status="pending")

            # 3) admin grant -> active
            admin_token = _login(
                client,
                username=settings.PROJECT.init_admin.username,
                password=settings.PROJECT.init_admin.password,
            )
            admin_headers = _auth_headers(admin_token)
            _grant_food_lib_to_user(client, admin_headers=admin_headers, user_id=user_id)
            # Grant 後 permission_epoch 遞增，需透過 refresh 換發新 token 才能存取最新權限
            client.cookies.clear()
            user_token = _refresh_access_token(client, user_refresh_token)
            user_headers = _auth_headers(user_token)
            _assert_food_lib_current_status(client, headers=user_headers, expected_status="active")

            # 4) /users/me 的 active_modules 也應反映 active
            _assert_food_lib_in_me_active_modules(client, headers=user_headers)
    finally:
        _dispose_engine()
        asyncio.run(_drop_schema())
