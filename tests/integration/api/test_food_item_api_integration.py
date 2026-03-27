from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.factory import create_app
from app.core.security import hash_password
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import SystemModule, User, UserModuleAccess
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


async def _seed_food_lib_users() -> dict[str, object]:
    """
    建立 schema + seed：
    - roles (admin/user)
    - SystemModule: FOOD_LIB
    - 兩個有 FOOD_LIB access 的一般使用者 + 一個沒 access 的使用者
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

        # 確保系統模組存在（require_module 會用它）
        module_stmt = select(SystemModule).where(SystemModule.code == "FOOD_LIB")
        food_lib_module = (await session.execute(module_stmt)).scalars().first()
        if food_lib_module is None:
            food_lib_module = SystemModule(
                code="FOOD_LIB",
                name="飲食紀錄",
                description="測試用 FOOD_LIB",
                is_active=True,
            )
            session.add(food_lib_module)
            await session.flush()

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

        user_repo = UserRepository(session)

        creator_username = f"food_creator_{uuid4().hex[:8]}"
        other_username = f"food_other_{uuid4().hex[:8]}"
        no_access_username = f"food_no_access_{uuid4().hex[:8]}"

        creator_email = f"{creator_username}@example.com"
        other_email = f"{other_username}@example.com"
        no_access_email = f"{no_access_username}@example.com"

        password = "password123"

        creator_user: User = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": creator_username,
                "email": creator_email,
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )
        other_user: User = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": other_username,
                "email": other_email,
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )
        _ = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": no_access_username,
                "email": no_access_email,
                "password_hash": hash_password(password),
                "is_active": True,
                "role_id": user_role.id,
            }
        )

        session.add_all(
            [
                UserModuleAccess(
                    user_id=creator_user.id,
                    module_id=food_lib_module.id,
                    status="active",
                ),
                UserModuleAccess(
                    user_id=other_user.id,
                    module_id=food_lib_module.id,
                    status="active",
                ),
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


def _create_food(client: TestClient, headers: dict[str, str], payload: dict[str, object]) -> int:
    resp = client.post(
        f"{settings.API_V1_STR}/food-items/",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return int(body["data"]["id"])


def _assert_create_food_conflict(client: TestClient, headers: dict[str, str], payload: dict[str, object]) -> None:
    resp = client.post(
        f"{settings.API_V1_STR}/food-items/",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 409
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "RES_CONFLICT"


def _assert_get_food(client: TestClient, headers: dict[str, str], food_id: int) -> dict[str, object]:
    resp = client.get(
        f"{settings.API_V1_STR}/food-items/{food_id}",
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert int(body["data"]["id"]) == food_id
    return body["data"]


def _patch_food_name(client: TestClient, headers: dict[str, str], food_id: int, new_name: str) -> dict[str, object]:
    resp = client.patch(
        f"{settings.API_V1_STR}/food-items/{food_id}",
        headers=headers,
        json={"name": new_name},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["name"] == new_name
    return body["data"]


def _search_food_ids_by_keyword(client: TestClient, headers: dict[str, str], keyword: str) -> list[int]:
    resp = client.get(
        f"{settings.API_V1_STR}/food-items/",
        headers=headers,
        params={"keyword": keyword, "page": 1, "per_page": 20},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    return [int(item["id"]) for item in body["data"]["items"]]


def _assert_delete_forbidden(client: TestClient, headers: dict[str, str], food_id: int) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/food-items/{food_id}",
        headers=headers,
    )
    assert resp.status_code == 403
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "AUTH_ACCESS_DENIED"


def _assert_delete_ok(client: TestClient, headers: dict[str, str], food_id: int) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/food-items/{food_id}",
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"] is True


def _assert_food_not_found(client: TestClient, headers: dict[str, str], food_id: int) -> None:
    resp = client.get(
        f"{settings.API_V1_STR}/food-items/{food_id}",
        headers=headers,
    )
    assert resp.status_code == 404
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "RES_NOT_FOUND"


def test_food_items_requires_food_lib_module_access_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        seed = asyncio.run(_seed_food_lib_users())

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            no_access_token = _login(
                client,
                username=seed["no_access_username"],
                password=seed["password"],
            )
            resp = client.get(
                f"{settings.API_V1_STR}/food-items/",
                headers=_auth_headers(no_access_token),
            )
            assert resp.status_code == 403
            body = resp.json()
            assert body["result"] is False
            assert body["code"] == "AUTH_ACCESS_DENIED"
    finally:
        asyncio.run(_drop_schema())


def test_food_items_crud_permissions_and_conflict_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        seed = asyncio.run(_seed_food_lib_users())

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

            create_payload = {
                "name": "同名食物測試",
                "brand": "TestBrand",
                "description": "for api test",
                "serving_amount": 100.0,
                "serving_unit": "g",
                "total_servings": 1.0,
                "calories": 378.0,
                "protein": 13.0,
                "fat": 8.0,
                "carbohydrates": 67.0,
            }

            food_id = _create_food(client, creator_headers, create_payload)
            _assert_create_food_conflict(client, creator_headers, create_payload)
            _assert_get_food(client, other_headers, food_id)
            _patch_food_name(client, other_headers, food_id, "更新後食物測試")
            assert food_id in _search_food_ids_by_keyword(
                client,
                creator_headers,
                keyword="更新後食物測試",
            )
            _assert_delete_forbidden(client, other_headers, food_id)
            _assert_delete_ok(client, creator_headers, food_id)
            _assert_food_not_found(client, creator_headers, food_id)
    finally:
        asyncio.run(_drop_schema())
