from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.redis import redis_manager
from app.features.image_transform.constants import (
    JOB_STREAM,
    MAX_PENDING_JOBS_PER_USER,
    PAYLOAD_FIELD,
    QUEUE_TIMEOUT_ERROR_MESSAGE,
    TIMEOUT_ERROR_MESSAGE,
)
from app.features.image_transform.models import ImageTransformJob
from app.features.image_transform.result_consumer import _build_service
from app.features.image_transform.schemas.job_message_schema import ImageTransformResultMessage
from app.shared.constants import ImageTransformStatus, ModuleCode
from app.utils.date_utils import now_utc
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

_URL = "/v1/image-transforms"

# 最小合法 PNG（1x1 透明像素）。
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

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


async def test_create_image_transform_given_user_without_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    token = await async_login(async_client, credentials)

    response = await _post(async_client, token, style_id=1)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 IMAGE_TOON 模組的權限"
    assert not any(upload_dir.iterdir())


async def test_create_image_transform_given_valid_png_will_persist_pending_job_and_enqueue(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)

    response = await _create(async_client, token)

    assert response.status_code == 200
    data = cast(dict[str, object], response.json()["data"])
    assert (data["status"], data["is_trial"], data["result_url"]) == ("pending", False, None)
    assert cast(dict[str, object], data["style"])["code"] == "cartoon"
    source_filename = cast(str, data["source_url"]).rsplit("/", 1)[-1]
    assert (upload_dir / source_filename).read_bytes() == _MINIMAL_PNG
    async with transactional_session_factory() as session:
        job = await session.get(ImageTransformJob, data["id"])
    assert job is not None
    assert (job.user_id, job.status) == (credentials.user_id, ImageTransformStatus.PENDING)
    [message] = await _enqueued_messages()
    assert (message["version"], message["job_id"], message["source_filename"]) == (2, data["id"], source_filename)
    params = cast(dict[str, object], message["params"])
    assert params == job.params
    assert (params["base_model"], params["strength"]) == ("toonyou_jp_98960.safetensors", 0.35)
    assert isinstance(params["seed"], int)


async def test_get_image_transform_options_given_seeded_styles_will_return_defaults_and_limits(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)

    response = await async_client.get(f"{_URL}/options", headers=auth_headers(token))

    assert response.status_code == 200
    data = response.json()["data"]
    assert [style["code"] for style in data["styles"]] == ["cartoon", "illustration"]
    assert data["styles"][0]["defaults"] == {"strength": 0.35, "steps": 20, "guidance_scale": 8.0, "seed": None}
    assert data["limits"]["strength"] == {"min": 0.2, "max": 0.6, "step": 0.05}
    assert data["limits"]["steps"] == {"min": 10, "max": 30, "step": 1}
    assert "base_model" not in data["styles"][0]


async def test_create_image_transform_given_param_overrides_will_store_and_return_them(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)

    response = await _create(async_client, token, strength="0.5", steps="30", seed="123")
    rejected = await _create(async_client, token, strength="0.95")

    assert response.status_code == 200
    assert response.json()["data"]["params"] == {"strength": 0.5, "steps": 30, "guidance_scale": 8.0, "seed": 123}
    assert rejected.status_code == 422
    assert len(list(upload_dir.iterdir())) == 1


async def test_get_image_transform_given_other_users_job_will_return_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    owner_token = await async_login(async_client, owner)
    job_id = (await _create(async_client, owner_token)).json()["data"]["id"]
    other_token = await async_login(async_client, other)

    own_response = await async_client.get(f"{_URL}/{job_id}", headers=auth_headers(owner_token))
    other_response = await async_client.get(f"{_URL}/{job_id}", headers=auth_headers(other_token))
    other_list = await async_client.get(_URL, headers=auth_headers(other_token))

    assert own_response.status_code == 200
    assert own_response.json()["data"]["id"] == job_id
    assert other_response.status_code == 404
    assert other_list.json()["data"]["items"] == []


async def test_create_image_transform_given_pending_limit_reached_will_reject_without_upload(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)
    for _ in range(MAX_PENDING_JOBS_PER_USER):
        assert (await _create(async_client, token)).status_code == 200
    stored_files = set(upload_dir.iterdir())

    response = await _create(async_client, token)
    list_response = await async_client.get(_URL, headers=auth_headers(token))

    assert response.status_code == 400
    assert "同時處理中的圖片" in response.json()["message"]
    assert set(upload_dir.iterdir()) == stored_files
    assert list_response.json()["data"]["total"] == MAX_PENDING_JOBS_PER_USER


async def test_image_transform_timeouts_given_queued_and_started_jobs_will_fail_only_expired_stage(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)
    ids = [(await _create(async_client, token)).json()["data"]["id"] for _ in range(MAX_PENDING_JOBS_PER_USER)]
    queued_long, queued_short, started = ids
    now = now_utc()
    async with transactional_session_factory() as session:
        service = _build_service(session, redis_manager.get_client())
        await service.apply_result(ImageTransformResultMessage(version=1, job_id=started, status="started"))
        await _set_job_times(session, queued_long, created_at=now - timedelta(hours=25))
        await _set_job_times(session, queued_short, created_at=now - timedelta(hours=2))
        first_count = await service.fail_stale_jobs()
        await _set_job_times(session, started, started_at=now - timedelta(hours=2))
        second_count = await service.fail_stale_jobs()
        jobs = {job_id: await session.get(ImageTransformJob, job_id, populate_existing=True) for job_id in ids}

    assert (first_count, second_count) == (1, 1)
    statuses = {job_id: (job.status, job.error_message) for job_id, job in jobs.items() if job is not None}
    assert statuses[queued_long] == ("failed", QUEUE_TIMEOUT_ERROR_MESSAGE)
    assert statuses[queued_short] == ("pending", None)
    assert statuses[started] == ("failed", TIMEOUT_ERROR_MESSAGE)


async def _set_job_times(session: AsyncSession, job_id: int, **values: datetime) -> None:
    await session.execute(update(ImageTransformJob).where(ImageTransformJob.id == job_id).values(**values))
    await session.commit()


async def _create(client: AsyncClient, token: str, **overrides: str) -> Response:
    """以 migration 內建的 cartoon 風格建立 Job；overrides 為選填的參數表單欄位。"""
    options = await client.get(f"{_URL}/options", headers=auth_headers(token))
    style_id = next(style["id"] for style in options.json()["data"]["styles"] if style["code"] == "cartoon")
    return await _post(client, token, style_id, **overrides)


async def _post(client: AsyncClient, token: str, style_id: int, **overrides: str) -> Response:
    return await client.post(
        _URL,
        headers=auth_headers(token),
        files={"file": ("photo.png", _MINIMAL_PNG, "image/png")},
        data={"style_id": str(style_id), **overrides},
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
