from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from httpx import AsyncClient, Response
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from app.core.config import settings
from app.database.redis import redis_manager
from app.features.image_transform.constants import JOB_STREAM, MODEL_INVENTORY_KEY, PAYLOAD_FIELD
from app.features.image_transform.models import ImageTransformStyle
from app.features.image_transform.repositories import ImageTransformStyleRepository
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

_ADMIN = f"{settings.API_V1_STR}/admin/image-transform"
_OPTIONS = f"{settings.API_V1_STR}/image-transforms/options"

# 最小合法 PNG（1x1 透明像素）。
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
_INVENTORY = {
    "updated_at": "2026-09-26T12:00:00Z",
    "models": [
        {"filename": "toon.safetensors", "kind": "checkpoint", "base": "sd15", "size_bytes": 10, "suggested_tags": []},
        {"filename": "icon.safetensors", "kind": "lora", "base": "sd15", "size_bytes": 5, "suggested_tags": ["icon"]},
    ],
}
_PARAMS: dict[str, object] = {
    "base_model": "toon.safetensors",
    "loras": [{"file": "icon.safetensors", "scale": 0.8}],
    "prompt": "game icon, food",
    "strength": 0.4,
    "steps": 20,
    "guidance_scale": 8.0,
}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """將每個案例的上傳目錄隔離至 pytest 暫存目錄。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


async def test_admin_image_transform_given_regular_user_will_deny_access(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)

    response = await async_client.get(f"{_ADMIN}/styles", headers=auth_headers(token))

    assert response.status_code == 403


async def test_admin_models_given_worker_offline_then_online_will_report_inventory(async_client: AsyncClient) -> None:
    headers = await _admin_headers(async_client)

    offline = await async_client.get(f"{_ADMIN}/models", headers=headers)
    await _publish_inventory()
    online = await async_client.get(f"{_ADMIN}/models", headers=headers)

    assert offline.json()["data"] == {"worker_online": False, "updated_at": None, "models": []}
    data = online.json()["data"]
    assert data["worker_online"] is True
    assert [model["filename"] for model in data["models"]] == ["toon.safetensors", "icon.safetensors"]


async def test_admin_create_style_given_worker_offline_or_duplicate_code_will_reject(async_client: AsyncClient) -> None:
    headers = await _admin_headers(async_client)
    body = {"code": "game_icon", "name": "遊戲圖示", "params": _PARAMS}

    offline = await async_client.post(f"{_ADMIN}/styles", headers=headers, json=body)
    await _publish_inventory()
    missing_model = await async_client.post(
        f"{_ADMIN}/styles", headers=headers, json={**body, "params": {**_PARAMS, "base_model": "gone.safetensors"}}
    )
    duplicate = await async_client.post(f"{_ADMIN}/styles", headers=headers, json={**body, "code": "cartoon"})

    assert offline.status_code == 409
    assert missing_model.status_code == 400
    assert "gone.safetensors" in missing_model.json()["message"]
    assert duplicate.status_code == 409


async def test_admin_create_style_given_real_unique_collision_will_return_conflict_without_partial_write(
    async_client: AsyncClient,
    transactional_session_factory: AsyncSessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-129：只模擬過期的前置查詢結果，flush／UNIQUE 約束與 rollback 使用真 DB。"""
    headers = await _admin_headers(async_client)
    await _publish_inventory()
    before = await async_client.get(f"{_ADMIN}/styles", headers=headers)
    existing = next(style for style in before.json()["data"] if style["code"] == "cartoon")
    checked_codes: list[str] = []

    async def precheck(self: ImageTransformStyleRepository, code: str) -> bool:
        checked_codes.append(code)
        return False

    monkeypatch.setattr(ImageTransformStyleRepository, "code_exists", precheck)

    response = await async_client.post(
        f"{_ADMIN}/styles", headers=headers, json={"code": "cartoon", "name": "不應寫入", "params": _PARAMS}
    )

    assert response.status_code == 409
    assert response.json()["message"] == "風格代碼 cartoon 已存在"
    assert checked_codes == ["cartoon"]
    after = await async_client.get(f"{_ADMIN}/styles", headers=headers)
    assert after.status_code == 200
    assert after.json()["data"] == before.json()["data"]
    async with transactional_session_factory() as session:
        stmt = select(ImageTransformStyle).where(ImageTransformStyle.code == "cartoon")
        rows = list((await session.scalars(stmt)).all())
        assert len(rows) == 1 and rows[0].id == existing["id"]


async def test_admin_style_lifecycle_given_valid_params_will_control_user_options(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _admin_headers(async_client)
    user_token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    await _publish_inventory()

    created = await async_client.post(
        f"{_ADMIN}/styles", headers=headers, json={"code": "game_icon", "name": "遊戲圖示", "params": _PARAMS}
    )
    style_id = created.json()["data"]["id"]
    visible = await _user_style_codes(async_client, user_token)
    patched = await async_client.patch(f"{_ADMIN}/styles/{style_id}", headers=headers, json={"is_active": False})
    hidden = await _user_style_codes(async_client, user_token)
    deleted = await async_client.delete(f"{_ADMIN}/styles/{style_id}", headers=headers)
    admin_codes = [
        style["code"] for style in (await async_client.get(f"{_ADMIN}/styles", headers=headers)).json()["data"]
    ]

    assert created.status_code == 200
    assert created.json()["data"]["params"]["loras"] == [{"file": "icon.safetensors", "scale": 0.8}]
    assert "game_icon" in visible
    assert patched.json()["data"]["is_active"] is False
    assert patched.json()["data"]["name"] == "遊戲圖示"
    assert "game_icon" not in hidden
    assert deleted.json()["data"] is True
    assert "game_icon" not in admin_codes


async def test_admin_trial_given_valid_params_will_enqueue_trial_job_and_reject_invalid_json(
    async_client: AsyncClient,
    upload_dir: Path,
) -> None:
    headers = await _admin_headers(async_client)
    await _publish_inventory()

    response = await _post_trial(async_client, headers, json.dumps({**_PARAMS, "steps": 60, "seed": 9}))
    invalid = await _post_trial(async_client, headers, json.dumps({**_PARAMS, "steps": 0}))
    detail = await async_client.get(
        f"{settings.API_V1_STR}/image-transforms/{response.json()['data']['id']}", headers=headers
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["is_trial"], data["style"], data["params"]["seed"]) == (True, None, 9)
    assert detail.status_code == 200
    [message] = await _enqueued_messages()
    assert (message["version"], cast(dict[str, object], message["params"])["steps"]) == (2, 60)
    assert invalid.status_code == 422
    assert len(list(upload_dir.iterdir())) == 1


# ─────────────────────────────────────────────────────────────────────────────


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    token = await async_cookie_login(
        client,
        username=settings.PROJECT.init_admin.username,
        password=settings.PROJECT.init_admin.password.get_secret_value(),
    )
    return auth_headers(token)


async def _publish_inventory() -> None:
    """模擬 worker 回報模型清單。"""
    async with redis_manager.get_client() as client:
        await client.set(MODEL_INVENTORY_KEY, json.dumps(_INVENTORY), ex=60)


async def _user_style_codes(client: AsyncClient, token: str) -> list[str]:
    response = await client.get(_OPTIONS, headers=auth_headers(token))
    return [style["code"] for style in response.json()["data"]["styles"]]


async def _post_trial(client: AsyncClient, headers: dict[str, str], params: str) -> Response:
    return await client.post(
        f"{_ADMIN}/trials",
        headers=headers,
        files={"file": ("photo.png", _MINIMAL_PNG, "image/png")},
        data={"params": params},
    )


async def _enqueued_messages() -> list[dict[str, object]]:
    async with redis_manager.get_client() as client:
        entries = await client.xrange(JOB_STREAM)
    assert isinstance(entries, list)
    messages: list[dict[str, object]] = []
    for _entry_id, fields in entries:
        assert fields is not None
        messages.append(json.loads(fields[PAYLOAD_FIELD]))
    return messages


async def test_trial_job_given_other_user_will_be_invisible_in_detail_and_list_while_admin_sees_it(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """R-099：Trial Run 只屬於建立它的 Admin，一般使用者既讀不到 detail 也列不到。"""
    headers = await _admin_headers(async_client)
    other_token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    await _publish_inventory()
    job_id = (await _post_trial(async_client, headers, json.dumps(_PARAMS))).json()["data"]["id"]

    other_detail = await async_client.get(
        f"{settings.API_V1_STR}/image-transforms/{job_id}", headers=auth_headers(other_token)
    )
    other_list = await async_client.get(f"{settings.API_V1_STR}/image-transforms", headers=auth_headers(other_token))
    admin_list = await async_client.get(f"{settings.API_V1_STR}/image-transforms", headers=headers)

    assert other_detail.status_code == 404
    assert other_list.json()["data"]["items"] == []
    assert job_id in [job["id"] for job in admin_list.json()["data"]["items"]]


async def test_job_params_given_style_edited_after_creation_will_keep_creation_time_snapshot(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """R-103：Job 保存建立當下的 Generation Params 快照，之後編輯 Style 不會改變既有 Job。"""
    headers = await _admin_headers(async_client)
    user_token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    await _publish_inventory()
    style_id = (
        await async_client.post(
            f"{_ADMIN}/styles", headers=headers, json={"code": "snapshot_case", "name": "快照測試", "params": _PARAMS}
        )
    ).json()["data"]["id"]
    created = await async_client.post(
        f"{settings.API_V1_STR}/image-transforms",
        headers=auth_headers(user_token),
        files={"file": ("photo.png", _MINIMAL_PNG, "image/png")},
        data={"style_id": str(style_id)},
    )
    job_id = created.json()["data"]["id"]
    original_params = created.json()["data"]["params"]

    edited = await async_client.patch(
        f"{_ADMIN}/styles/{style_id}", headers=headers, json={"params": {**_PARAMS, "strength": 0.6, "steps": 30}}
    )
    detail = await async_client.get(
        f"{settings.API_V1_STR}/image-transforms/{job_id}", headers=auth_headers(user_token)
    )

    assert edited.status_code == 200
    assert edited.json()["data"]["params"]["strength"] == 0.6
    assert detail.json()["data"]["params"] == original_params
    assert original_params["strength"] == 0.4
    [message] = await _enqueued_messages()
    assert cast(dict[str, object], message["params"])["strength"] == 0.4


async def test_admin_endpoints_given_inventory_read_fails_will_return_503(
    async_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-100：模型清單讀取遇到 Redis 失敗時，Admin 的 models 與建立 Style 都回 503 而不是 500。"""
    headers = await _admin_headers(async_client)
    original_get = Redis.get

    async def get_failing_for_inventory(self: Redis, name: str, *args: object, **kwargs: object) -> object:
        if name == MODEL_INVENTORY_KEY:  # 只讓模型清單讀取失敗，登入驗證等其他 Redis 讀取照常
            raise RedisConnectionError("down")
        return await original_get(self, name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Redis, "get", get_failing_for_inventory)
    models = await async_client.get(f"{_ADMIN}/models", headers=headers)
    created = await async_client.post(
        f"{_ADMIN}/styles", headers=headers, json={"code": "redis_down", "name": "x", "params": _PARAMS}
    )

    assert (models.status_code, created.status_code) == (503, 503)
