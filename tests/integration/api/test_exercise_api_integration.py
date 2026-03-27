from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.core.security import hash_password
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import SystemModule, UserModuleAccess
from app.repositories.user_repo import UserRepository
from app.repositories.user_role_repo import UserRoleRepository


def _auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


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


async def _seed_exercise_lib_users() -> dict[str, object]:
    """
    建立 schema + seed：
    - user/admin roles
    - SystemModule: EXERCISE_LIB
    - creator/other 有 active 權限；no_access 沒有權限
    """
    await _create_schema()

    async with AsyncSessionLocal() as session:
        role_repo = UserRoleRepository(session)
        user_role = await role_repo.get_by_name("user")
        if user_role is None:
            user_role = await role_repo.create(
                {
                    "name": "user",
                    "display_name": "一般會員",
                    "permissions": [],
                    "is_default": True,
                }
            )

        admin_role = await role_repo.get_by_name("admin")
        if admin_role is None:
            admin_role = await role_repo.create(
                {
                    "name": "admin",
                    "display_name": "超級管理員",
                    "permissions": ["all"],
                    "is_default": False,
                }
            )

        module = SystemModule(
            code="EXERCISE_LIB",
            name="健身動作庫",
            description="測試用 EXERCISE_LIB",
            is_active=True,
        )
        session.add(module)
        await session.flush()
        module_id = module.id

        user_repo = UserRepository(session)
        password = "password123"

        creator_username = f"ex_creator_{uuid4().hex[:8]}"
        other_username = f"ex_other_{uuid4().hex[:8]}"
        no_access_username = f"ex_no_access_{uuid4().hex[:8]}"

        creator_user = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": creator_username,
                "email": f"{creator_username}@example.com",
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )
        other_user = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": other_username,
                "email": f"{other_username}@example.com",
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )
        _ = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": no_access_username,
                "email": f"{no_access_username}@example.com",
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )

        session.add_all(
            [
                UserModuleAccess(user_id=creator_user.id, module_id=module_id, status="active"),
                UserModuleAccess(user_id=other_user.id, module_id=module_id, status="active"),
            ]
        )

        await session.commit()
        await engine.dispose()

        return {
            "creator_username": creator_username,
            "other_username": other_username,
            "no_access_username": no_access_username,
            "password": password,
        }


def _override_email_sender_if_needed(app) -> None:
    app.dependency_overrides[ResendEmailSender] = lambda: None


def _login(client: TestClient, *, username: str, password: str) -> str:
    resp = client.post(
        f"{settings.API_V1_STR}/auth/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return body["data"]["access_token"]


def _create_exercise(client: TestClient, headers: dict[str, str], payload: dict[str, object]) -> int:
    resp = client.post(
        f"{settings.API_V1_STR}/exercises/",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return int(body["data"]["id"])


def _assert_create_exercise_conflict(client: TestClient, headers: dict[str, str], payload: dict[str, object]) -> None:
    resp = client.post(
        f"{settings.API_V1_STR}/exercises/",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 409
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "RES_CONFLICT"


def _patch_exercise_name(client: TestClient, headers: dict[str, str], exercise_id: int, new_name: str) -> None:
    resp = client.patch(
        f"{settings.API_V1_STR}/exercises/{exercise_id}",
        headers=headers,
        json={"name": new_name},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["name"] == new_name


def _assert_search_contains_exercise_id(
    client: TestClient,
    headers: dict[str, str],
    *,
    keyword: str,
    exercise_id: int,
) -> None:
    resp = client.get(
        f"{settings.API_V1_STR}/exercises/",
        headers=headers,
        params={"keyword": keyword, "page": 1, "per_page": 20},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert any(int(item["id"]) == exercise_id for item in body["data"]["items"])


def _assert_delete_forbidden(client: TestClient, headers: dict[str, str], exercise_id: int) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/exercises/{exercise_id}",
        headers=headers,
    )
    assert resp.status_code == 403
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "AUTH_ACCESS_DENIED"


def _assert_delete_ok(client: TestClient, headers: dict[str, str], exercise_id: int) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/exercises/{exercise_id}",
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"] is True


def _assert_get_not_found(client: TestClient, headers: dict[str, str], exercise_id: int) -> None:
    resp = client.get(
        f"{settings.API_V1_STR}/exercises/{exercise_id}",
        headers=headers,
    )
    assert resp.status_code == 404
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "RES_NOT_FOUND"


def test_exercises_requires_exercise_lib_module_access_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        seed = asyncio.run(_seed_exercise_lib_users())
        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            token = _login(
                client,
                username=seed["no_access_username"],
                password=seed["password"],
            )
            resp = client.get(
                f"{settings.API_V1_STR}/exercises/",
                headers=_auth_headers(token),
            )
            assert resp.status_code == 403
            body = resp.json()
            assert body["result"] is False
            assert body["code"] == "AUTH_ACCESS_DENIED"
    finally:
        asyncio.run(_drop_schema())


def test_exercises_crud_permissions_and_conflict_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        seed = asyncio.run(_seed_exercise_lib_users())
        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            creator_token = _login(
                client,
                username=seed["creator_username"],
                password=seed["password"],
            )
            other_token = _login(
                client,
                username=seed["other_username"],
                password=seed["password"],
            )

            creator_headers = _auth_headers(creator_token)
            other_headers = _auth_headers(other_token)

            payload = {
                "name": "槓鈴臥推 API 測試",
                "part": "胸",
                "exercise_type": "barbell",
                "description": "for api test",
            }

            exercise_id = _create_exercise(client, creator_headers, payload)
            _assert_create_exercise_conflict(client, creator_headers, payload)

            _patch_exercise_name(client, other_headers, exercise_id, "更新後槓鈴臥推 API 測試")
            _assert_search_contains_exercise_id(
                client,
                creator_headers,
                keyword="更新後槓鈴臥推 API 測試",
                exercise_id=exercise_id,
            )

            _assert_delete_forbidden(client, other_headers, exercise_id)
            _assert_delete_ok(client, creator_headers, exercise_id)
            _assert_get_not_found(client, creator_headers, exercise_id)
    finally:
        asyncio.run(_drop_schema())
