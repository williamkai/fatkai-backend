from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.services import ResendEmailSender
from app.core.config import settings
from app.core.constants import ACTIVITY_MULTIPLIERS, ActivityLevel
from app.core.factory import create_app
from app.core.security import hash_password
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import SystemModule, UserModuleAccess
from app.repositories.user_profile_repo import UserProfileRepository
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


async def _seed_body_metric_users_with_profiles() -> dict[str, object]:
    """建立 schema 並 seed：BODY_METRIC + owner/other/no_access + owner profile。"""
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
            await role_repo.create(
                {
                    "name": "admin",
                    "display_name": "超級管理員",
                    "permissions": ["all"],
                    "is_default": False,
                }
            )

        module = SystemModule(
            code="BODY_METRIC",
            name="體態數據",
            description="測試用 BODY_METRIC",
            is_active=True,
        )
        session.add(module)
        await session.flush()

        module_id = module.id

        user_repo = UserRepository(session)
        password = "password123"

        owner_username = f"bm_owner_{uuid4().hex[:8]}"
        other_username = f"bm_other_{uuid4().hex[:8]}"
        no_access_username = f"bm_no_access_{uuid4().hex[:8]}"

        owner_user = await user_repo.create(
            {
                "user_uuid": str(uuid4()),
                "username": owner_username,
                "email": f"{owner_username}@example.com",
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
                UserModuleAccess(user_id=owner_user.id, module_id=module_id, status="active"),
                UserModuleAccess(user_id=other_user.id, module_id=module_id, status="active"),
            ]
        )

        # owner profile for BMR/TDEE
        profile_repo = UserProfileRepository(session)
        await profile_repo.upsert(
            owner_user.id,
            {"gender": "M", "birthday": date(1990, 1, 1)},
        )

        await session.commit()
        await engine.dispose()

        return {
            "owner_username": owner_username,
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


def _calc_expected_bmr_tdee(
    *,
    weight: float,
    height: float,
    gender: str,
    birthday: date,
    activity_level: str,
) -> tuple[float, float]:
    today = datetime.now(UTC).date()
    age = today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))
    if gender.upper() == "M":
        bmr = (10 * weight) + (6.25 * height) - (5 * age) + 5
    else:
        bmr = (10 * weight) + (6.25 * height) - (5 * age) - 161
    bmr = round(bmr, 2)
    multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel(activity_level)]
    tdee = round(bmr * multiplier, 2)
    return bmr, tdee


def _assert_create_body_metric_log(
    client: TestClient,
    headers: dict[str, str],
    *,
    payload: dict[str, object],
    expected_bmr: float,
    expected_tdee: float,
) -> int:
    resp = client.post(
        f"{settings.API_V1_STR}/body-metrics/",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["bmr"] == expected_bmr
    assert body["data"]["tdee"] == expected_tdee
    return int(body["data"]["id"])


def _assert_create_body_metric_log_conflict(
    client: TestClient,
    headers: dict[str, str],
    *,
    payload: dict[str, object],
) -> None:
    resp = client.post(
        f"{settings.API_V1_STR}/body-metrics/",
        headers=headers,
        json=payload,
    )
    assert resp.status_code == 409
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "RES_CONFLICT"


def _assert_update_body_metric_recalc(
    client: TestClient,
    headers: dict[str, str],
    *,
    log_id: int,
    new_weight: float,
    expected_bmr: float,
    expected_tdee: float,
) -> None:
    resp = client.patch(
        f"{settings.API_V1_STR}/body-metrics/{log_id}",
        headers=headers,
        json={"weight": new_weight},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["bmr"] == expected_bmr
    assert body["data"]["tdee"] == expected_tdee


def _assert_delete_body_metric_forbidden(
    client: TestClient,
    headers: dict[str, str],
    *,
    log_id: int,
) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/body-metrics/{log_id}",
        headers=headers,
    )
    assert resp.status_code == 403
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "AUTH_ACCESS_DENIED"


def _assert_delete_body_metric_ok(
    client: TestClient,
    headers: dict[str, str],
    *,
    log_id: int,
) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/body-metrics/{log_id}",
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"] is True


def _assert_delete_body_metric_not_found(
    client: TestClient,
    headers: dict[str, str],
    *,
    log_id: int,
) -> None:
    resp = client.delete(
        f"{settings.API_V1_STR}/body-metrics/{log_id}",
        headers=headers,
    )
    assert resp.status_code == 404
    body = resp.json()
    assert body["result"] is False
    assert body["code"] == "RES_NOT_FOUND"


def test_body_metrics_requires_body_metric_module_access_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        seed = asyncio.run(_seed_body_metric_users_with_profiles())

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            token = _login(
                client,
                username=seed["no_access_username"],
                password=seed["password"],
            )
            resp = client.post(
                f"{settings.API_V1_STR}/body-metrics/",
                headers=_auth_headers(token),
                json={"weight": 70.0, "height": 175.0, "activity_level": "moderate"},
            )
            assert resp.status_code == 403
            body = resp.json()
            assert body["result"] is False
            assert body["code"] == "AUTH_ACCESS_DENIED"
    finally:
        asyncio.run(_drop_schema())


def test_body_metrics_create_conflict_update_recalc_and_delete_permissions_http_flow() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    try:
        seed = asyncio.run(_seed_body_metric_users_with_profiles())
        today = datetime.now(UTC).date()

        record_date_str = today.isoformat()
        gender = "M"
        birthday = date(1990, 1, 1)
        activity_level = "moderate"

        weight_1 = 70.0
        height = 175.0
        weight_2 = 72.0

        expected_bmr_1, expected_tdee_1 = _calc_expected_bmr_tdee(
            weight=weight_1,
            height=height,
            gender=gender,
            birthday=birthday,
            activity_level=activity_level,
        )

        expected_bmr_2, expected_tdee_2 = _calc_expected_bmr_tdee(
            weight=weight_2,
            height=height,
            gender=gender,
            birthday=birthday,
            activity_level=activity_level,
        )

        app = create_app()
        _override_email_sender_if_needed(app)

        with TestClient(app) as client:
            owner_token = _login(
                client,
                username=seed["owner_username"],
                password=seed["password"],
            )
            other_token = _login(
                client,
                username=seed["other_username"],
                password=seed["password"],
            )
            owner_headers = _auth_headers(owner_token)
            other_headers = _auth_headers(other_token)

            create_payload = {
                "record_date": record_date_str,
                "weight": weight_1,
                "height": height,
                "activity_level": activity_level,
            }

            log_id = _assert_create_body_metric_log(
                client,
                owner_headers,
                payload=create_payload,
                expected_bmr=expected_bmr_1,
                expected_tdee=expected_tdee_1,
            )

            _assert_create_body_metric_log_conflict(client, owner_headers, payload=create_payload)

            _assert_update_body_metric_recalc(
                client,
                owner_headers,
                log_id=log_id,
                new_weight=weight_2,
                expected_bmr=expected_bmr_2,
                expected_tdee=expected_tdee_2,
            )

            _assert_delete_body_metric_forbidden(client, other_headers, log_id=log_id)
            _assert_delete_body_metric_ok(client, owner_headers, log_id=log_id)
            _assert_delete_body_metric_not_found(client, owner_headers, log_id=log_id)
    finally:
        asyncio.run(_drop_schema())
