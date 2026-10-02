from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError
from app.database.redis import redis_manager
from app.features.file.models import FileResource
from app.features.file.repositories import FileResourceRepository
from app.features.image_transform import result_consumer
from app.features.image_transform.constants import (
    JOB_STREAM,
    MAX_PENDING_JOBS_PER_USER,
    PAYLOAD_FIELD,
    QUEUE_TIMEOUT_ERROR_MESSAGE,
    RESULT_CONSUMER_GROUP,
    RESULT_STREAM,
    TIMEOUT_ERROR_MESSAGE,
)
from app.features.image_transform.models import ImageTransformJob
from app.features.image_transform.result_consumer import ImageTransformResultConsumer, _build_service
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


async def test_create_image_transform_given_valid_png_will_link_job_to_owned_source_file_resource(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    """R-098：Job 的 source_file_id 指向這次上傳建立的 FileResource，且該檔案的 owner 就是 Job owner。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)

    data = (await _create(async_client, token)).json()["data"]

    async with transactional_session_factory() as session:
        job = await session.get(ImageTransformJob, data["id"])
        assert job is not None
        source = await session.get(FileResource, job.source_file_id)
    assert source is not None
    assert source.user_id == job.user_id == credentials.user_id
    assert source.url == data["source_url"]


async def test_image_transform_read_given_owner_will_list_job_and_expose_stable_response_shape(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    upload_dir: Path,
) -> None:
    """R-099／R-100：owner 的 list 含該 Job；envelope 與 Job／options 欄位集固定，未完成時 nullable 欄位為 null。"""
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    headers = auth_headers(token)
    job_id = (await _create(async_client, token)).json()["data"]["id"]

    detail = await async_client.get(f"{_URL}/{job_id}", headers=headers)
    listing = await async_client.get(_URL, headers=headers)
    options = await async_client.get(f"{_URL}/options", headers=headers)

    job_keys = {
        "id",
        "style",
        "is_trial",
        "params",
        "status",
        "error_message",
        "source_url",
        "result_url",
        "created_at",
        "completed_at",
    }
    assert set(detail.json()) == {"result", "code", "message", "data"}
    assert set(detail.json()["data"]) == job_keys
    assert detail.json()["data"]["result_url"] is None
    assert detail.json()["data"]["error_message"] is None
    assert detail.json()["data"]["completed_at"] is None
    assert job_id in [job["id"] for job in listing.json()["data"]["items"]]
    assert set(listing.json()["data"]["items"][0]) == job_keys
    assert set(options.json()["data"]) == {"styles", "limits"}


async def test_apply_result_given_result_arrives_after_job_already_failed_will_keep_failed_and_discard_output(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    """R-102：Job 已被逾時標記為 failed 之後才到的成功結果，不可翻轉狀態，產出檔要被清掉、不建立 FileResource。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    token = await async_login(async_client, credentials)
    job_id = (await _create(async_client, token)).json()["data"]["id"]
    output = f"{'c' * 32}.png"
    (upload_dir / output).write_bytes(_MINIMAL_PNG)
    async with transactional_session_factory() as session:
        await _set_job_times(session, job_id, created_at=now_utc() - timedelta(hours=25))
        service = _build_service(session, redis_manager.get_client())
        assert await service.fail_stale_jobs() == 1
        await service.apply_result(
            ImageTransformResultMessage(version=1, job_id=job_id, status="succeeded", output_filename=output)
        )
        job = await session.get(ImageTransformJob, job_id, populate_existing=True)
        registered = (
            (await session.execute(select(FileResource).where(FileResource.url.like(f"%{output}")))).scalars().all()
        )

    assert job is not None
    assert (job.status, job.result_file_id) == (ImageTransformStatus.FAILED, None)
    assert not (upload_dir / output).exists()
    assert registered == []


@pytest.mark.parametrize("status", ["succeeded", "failed"])
async def test_delete_image_transform_given_finished_job_will_remove_job_and_unbound_files(
    status: str,
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    data = (await _create(async_client, token)).json()["data"]
    job_id = data["id"]
    await _complete_job(transactional_session_factory, upload_dir, job_id, status=status)

    response = await async_client.delete(f"{_URL}/{job_id}", headers=auth_headers(token))
    detail = await async_client.get(f"{_URL}/{job_id}", headers=auth_headers(token))
    listing = await async_client.get(_URL, headers=auth_headers(token))
    repeated = await async_client.delete(f"{_URL}/{job_id}", headers=auth_headers(token))

    assert response.status_code == 200 and response.json()["data"] is True
    assert detail.status_code == repeated.status_code == 404
    assert listing.json()["data"]["total"] == 0
    assert not any(upload_dir.iterdir())
    async with transactional_session_factory() as session:
        assert await session.get(ImageTransformJob, job_id) is None
        assert list((await session.scalars(select(FileResource))).all()) == []


@pytest.mark.parametrize("started", [False, True], ids=["queued", "running"])
async def test_delete_image_transform_given_pending_job_will_return_conflict_and_keep_source(
    started: bool,
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    data = (await _create(async_client, token)).json()["data"]
    if started:
        async with transactional_session_factory() as session:
            await _build_service(session, redis_manager.get_client()).apply_result(
                ImageTransformResultMessage(version=1, job_id=data["id"], status="started")
            )

    response = await async_client.delete(f"{_URL}/{data['id']}", headers=auth_headers(token))
    detail = await async_client.get(f"{_URL}/{data['id']}", headers=auth_headers(token))

    assert response.status_code == 409
    assert detail.status_code == 200 and detail.json()["data"]["status"] == "pending"
    assert (upload_dir / data["source_url"].rsplit("/", 1)[-1]).read_bytes() == _MINIMAL_PNG


async def test_delete_image_transform_given_other_users_job_will_return_not_found_and_keep_files(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    owner = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    other = await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    owner_token = await async_login(async_client, owner)
    job_id = (await _create(async_client, owner_token)).json()["data"]["id"]
    await _complete_job(transactional_session_factory, upload_dir, job_id)
    other_token = await async_login(async_client, other)

    response = await async_client.delete(f"{_URL}/{job_id}", headers=auth_headers(other_token))
    detail = await async_client.get(f"{_URL}/{job_id}", headers=auth_headers(owner_token))

    assert response.status_code == 404
    assert detail.status_code == 200
    assert len(list(upload_dir.iterdir())) == 2


async def test_delete_image_transform_given_missing_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    token = await async_login(async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES})))

    response = await async_client.delete(f"{_URL}/999999", headers=auth_headers(token))

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 IMAGE_TOON 模組的權限"


async def test_delete_image_transform_given_note_reference_and_replayed_result_will_preserve_result_image(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    token = await async_login(
        async_client,
        await api_user_factory.create(
            module_codes=frozenset({ModuleCode.IMAGE_TOON, ModuleCode.NOTE, ModuleCode.FILES})
        ),
    )
    job_id = (await _create(async_client, token)).json()["data"]["id"]
    output = await _complete_job(transactional_session_factory, upload_dir, job_id)
    detail = (await async_client.get(f"{_URL}/{job_id}", headers=auth_headers(token))).json()["data"]
    note = await async_client.post(
        "/v1/notes/",
        headers=auth_headers(token),
        json={"title": "保留圖片", "content": f"![結果圖]({detail['result_url']})"},
    )
    assert note.status_code == 200

    response = await async_client.delete(f"{_URL}/{job_id}", headers=auth_headers(token))
    async with transactional_session_factory() as session:
        await _build_service(session, redis_manager.get_client()).apply_result(
            ImageTransformResultMessage(version=1, job_id=job_id, status="succeeded", output_filename=output)
        )
        files = list((await session.scalars(select(FileResource))).all())
        assert [record.url for record in files] == [detail["result_url"]]
        assert await session.get(ImageTransformJob, job_id) is None
    persisted = await async_client.get(f"/v1/notes/{note.json()['data']['id']}", headers=auth_headers(token))

    assert response.status_code == 200
    assert persisted.status_code == 200
    assert persisted.json()["data"]["images"][0]["url"] == detail["result_url"]
    assert (upload_dir / output).read_bytes() == _MINIMAL_PNG
    assert not (upload_dir / detail["source_url"].rsplit("/", 1)[-1]).exists()


async def test_delete_image_transform_given_failed_job_and_late_result_will_discard_output(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
) -> None:
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    job_id = (await _create(async_client, token)).json()["data"]["id"]
    await _complete_job(transactional_session_factory, upload_dir, job_id, status="failed")
    response = await async_client.delete(f"{_URL}/{job_id}", headers=auth_headers(token))
    output = f"{'d' * 32}.png"
    (upload_dir / output).write_bytes(_MINIMAL_PNG)

    async with transactional_session_factory() as session:
        await _build_service(session, redis_manager.get_client()).apply_result(
            ImageTransformResultMessage(version=1, job_id=job_id, status="succeeded", output_filename=output)
        )
        assert await session.get(ImageTransformJob, job_id) is None
        assert list((await session.scalars(select(FileResource))).all()) == []

    assert response.status_code == 200
    assert not any(upload_dir.iterdir())


async def test_delete_image_transform_given_file_delete_failure_will_roll_back_job_and_keep_disk_files(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    job_id = (await _create(async_client, token)).json()["data"]["id"]
    await _complete_job(transactional_session_factory, upload_dir, job_id)
    monkeypatch.setattr(
        FileResourceRepository,
        "delete_by_ids",
        AsyncMock(spec=FileResourceRepository.delete_by_ids, side_effect=DatabaseError()),
    )

    response = await async_client.delete(f"{_URL}/{job_id}", headers=auth_headers(token))
    detail = await async_client.get(f"{_URL}/{job_id}", headers=auth_headers(token))

    assert response.status_code == 500
    assert detail.status_code == 200 and detail.json()["data"]["status"] == "succeeded"
    assert len(list(upload_dir.iterdir())) == 2
    async with transactional_session_factory() as session:
        assert await session.get(ImageTransformJob, job_id) is not None
        assert len(list((await session.scalars(select(FileResource))).all())) == 2


async def test_consumer_given_success_and_redelivery_will_persist_one_result_keep_file_and_ack(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-102：保留正式 handler／Service／Repository，串起真 Redis、DB 與暫存磁碟。"""
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    data = (await _create(async_client, token)).json()["data"]
    output = f"{'d' * 32}.png"
    (upload_dir / output).write_bytes(_MINIMAL_PNG)
    monkeypatch.setattr(result_consumer, "AsyncSessionLocal", transactional_session_factory)
    message = ImageTransformResultMessage(version=1, job_id=data["id"], status="succeeded", output_filename=output)

    await _consume_result(message)
    await _consume_result(message)

    detail = await async_client.get(f"{_URL}/{data['id']}", headers=auth_headers(token))
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "succeeded"
    async with transactional_session_factory() as session:
        job = await session.get(ImageTransformJob, data["id"])
        assert job is not None and job.result_file_id is not None
        files = list((await session.scalars(select(FileResource))).all())
        result_file = next(file for file in files if file.id == job.result_file_id)
        assert result_file.user_id == job.user_id
        assert result_file.url == detail.json()["data"]["result_url"]
        assert len(files) == 2
    assert (upload_dir / output).read_bytes() == _MINIMAL_PNG
    assert (upload_dir / data["source_url"].rsplit("/", 1)[-1]).exists()


async def test_consumer_given_database_write_failure_will_ack_cleanup_output_and_leave_job_for_timeout(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回寫失敗仍 ACK 是既有契約；檔案補償、DB rollback 與後續逾時必須一起成立。"""
    token = await async_login(
        async_client, await api_user_factory.create(module_codes=frozenset({ModuleCode.IMAGE_TOON}))
    )
    data = (await _create(async_client, token)).json()["data"]
    output = f"{'e' * 32}.png"
    (upload_dir / output).write_bytes(_MINIMAL_PNG)
    monkeypatch.setattr(result_consumer, "AsyncSessionLocal", transactional_session_factory)
    failed_write = AsyncMock(spec=FileResourceRepository.create, side_effect=DatabaseError())
    monkeypatch.setattr(FileResourceRepository, "create", failed_write)

    await _consume_result(
        ImageTransformResultMessage(version=1, job_id=data["id"], status="succeeded", output_filename=output)
    )
    failed_write.assert_awaited_once()

    detail = await async_client.get(f"{_URL}/{data['id']}", headers=auth_headers(token))
    assert detail.json()["data"]["status"] == "pending"
    assert detail.json()["data"]["result_url"] is None
    assert not (upload_dir / output).exists()
    assert (upload_dir / data["source_url"].rsplit("/", 1)[-1]).exists()
    async with transactional_session_factory() as session:
        assert len(list((await session.scalars(select(FileResource))).all())) == 1
        await session.execute(
            update(ImageTransformJob)
            .where(ImageTransformJob.id == data["id"])
            .values(created_at=now_utc() - timedelta(hours=25))
        )
        assert await _build_service(session, redis_manager.get_client()).fail_stale_jobs() == 1
    final = await async_client.get(f"{_URL}/{data['id']}", headers=auth_headers(token))
    assert final.json()["data"]["status"] == "failed"


async def _consume_result(message: ImageTransformResultMessage) -> None:
    consumer = ImageTransformResultConsumer()
    try:
        await consumer._ensure_group()
        await consumer._redis.xadd(RESULT_STREAM, {PAYLOAD_FIELD: message.model_dump_json()})
        await consumer._consume_once()
        pending = await consumer._redis.xpending(RESULT_STREAM, RESULT_CONSUMER_GROUP)
        assert isinstance(pending, dict) and pending["pending"] == 0
    finally:
        await consumer._redis.aclose()


async def _complete_job(
    session_factory: AsyncSessionFactory, upload_dir: Path, job_id: int, *, status: str = "succeeded"
) -> str:
    """透過正式結果回寫流程結束 Job，讓刪除測試驗證實際 FileResource 與磁碟生命週期。"""
    output = f"{'b' * 32}.png"
    values: dict[str, object] = {"version": 1, "job_id": job_id, "status": status}
    if status == "succeeded":
        (upload_dir / output).write_bytes(_MINIMAL_PNG)
        values["output_filename"] = output
    else:
        values["error"] = "轉換失敗"
    async with session_factory() as session:
        await _build_service(session, redis_manager.get_client()).apply_result(
            ImageTransformResultMessage.model_validate(values)
        )
    return output
