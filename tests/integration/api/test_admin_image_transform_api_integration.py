from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.database.redis import redis_manager
from app.features.image_transform.constants import JOB_STREAM, MODEL_INVENTORY_KEY, PAYLOAD_FIELD
from app.shared.constants import ModuleCode
from tests.support.api_client import async_cookie_login, async_login, auth_headers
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
