# tests/services/test_image_transform_service.py
"""ImageTransformService 單元測試（建立 Job、排入佇列、worker 結果回寫與逾時掃描）。"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BusinessError, DatabaseError, NotFoundError
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.image_transform.constants import (
    ERROR_MESSAGE_MAX_LENGTH,
    JOB_STREAM,
    MAX_PENDING_JOBS_PER_USER,
    PAYLOAD_FIELD,
    PROCESSING_TIMEOUT,
    QUEUE_TIMEOUT,
    QUEUE_TIMEOUT_ERROR_MESSAGE,
    TIMEOUT_ERROR_MESSAGE,
    UNREGISTERED_OUTPUT_MIN_AGE,
)
from app.features.image_transform.model_inventory import ModelInventoryReader
from app.features.image_transform.repositories import ImageTransformJobRepository, ImageTransformStyleRepository
from app.features.image_transform.schemas.generation_params_schema import GenerationParams
from app.features.image_transform.schemas.image_transform_schema import ImageTransformParamOverrides
from app.features.image_transform.schemas.job_message_schema import ImageTransformResultMessage
from app.features.image_transform.services import ImageTransformService
from app.shared.constants import ImageTransformStatus

_SOURCE_URL = "/v1/files/public/" + "a" * 32 + ".png"
_OUTPUT_FILENAME = "b" * 32 + ".png"
_STYLE_PARAMS: dict[str, object] = {
    "base_model": "toon.safetensors",
    "loras": [{"file": "food.safetensors", "scale": 0.8}],
    "prompt": "anime style food",
    "negative_prompt": "photo",
    "strength": 0.35,
    "steps": 20,
    "guidance_scale": 8.0,
    "size": 512,
    "seed": None,
    "clip_skip": 2,
    "scheduler": "dpmpp_2m_karras",
}


def _job(
    *,
    job_id: int = 7,
    user_id: int = 1,
    status: ImageTransformStatus = ImageTransformStatus.PENDING,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=job_id,
        user_id=user_id,
        style=SimpleNamespace(id=1, code="cartoon", name="動畫風格"),
        is_trial=False,
        params={**_STYLE_PARAMS, "seed": 5},
        status=status,
        error_message=None,
        source_file=SimpleNamespace(url=_SOURCE_URL),
        result_file=None,
        created_at=datetime(2026, 9, 24, tzinfo=UTC),
        completed_at=None,
    )


def _style(*, seed: int | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=1, code="cartoon", name="動畫風格", description="", params={**_STYLE_PARAMS, "seed": seed}
    )


def _service() -> tuple[ImageTransformService, AsyncMock, AsyncMock, AsyncMock, AsyncMock]:
    session = AsyncMock(spec=AsyncSession)
    job_repo = AsyncMock(spec=ImageTransformJobRepository)
    style_repo = AsyncMock(spec=ImageTransformStyleRepository)
    style_repo.get_not_deleted = AsyncMock(return_value=_style())
    file_service = AsyncMock(spec=FileService)
    redis = AsyncMock(spec=Redis)
    # redis-py 的 xadd 型別宣告為同步回傳 Awaitable，spec mock 會產生同步 MagicMock，需明確指定
    redis.xadd = AsyncMock()
    service = ImageTransformService(
        session=session, job_repo=job_repo, style_repo=style_repo, file_service=file_service, redis=redis
    )
    service.inventory = AsyncMock(spec=ModelInventoryReader)
    return service, session, job_repo, file_service, redis


def _no_overrides() -> ImageTransformParamOverrides:
    return ImageTransformParamOverrides()


def _result(status: str = "succeeded", **overrides: object) -> ImageTransformResultMessage:
    data: dict[str, object] = {"version": 1, "job_id": 7, "status": status}
    if status == "succeeded":
        data["output_filename"] = _OUTPUT_FILENAME
    data.update(overrides)
    return ImageTransformResultMessage.model_validate(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_pending_count_check_will_lock_user_before_counting_pending_jobs() -> None:
    """計數前必須先取得 per-user advisory lock，否則併發請求會同時通過 3 個處理中上限。"""
    service, _, job_repo, _, _ = _service()
    events: list[str] = []
    job_repo.lock_user_job_creation = AsyncMock(side_effect=lambda _uid: events.append("lock"))
    job_repo.count_pending_by_user = AsyncMock(
        side_effect=lambda _uid: (events.append("count"), MAX_PENDING_JOBS_PER_USER)[1]
    )

    with pytest.raises(BusinessError):
        await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    assert events == ["lock", "count"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_pending_limit_reached_will_raise_without_upload() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=MAX_PENDING_JOBS_PER_USER)

    with pytest.raises(BusinessError, match="同時處理中的圖片"):
        await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    file_service._upload_file_uncommitted.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_valid_upload_will_commit_before_enqueue_source_filename() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    job_repo.get_owned_with_files = AsyncMock(return_value=_job())
    call_order: list[str] = []
    file_service.commit_or_cleanup = AsyncMock(side_effect=lambda *_: call_order.append("commit"))
    redis.xadd = AsyncMock(side_effect=lambda *_, **__: call_order.append("xadd"))

    result = await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    assert call_order == ["commit", "xadd"]
    created = job_repo.create.await_args.args[0]
    assert (created["user_id"], created["source_file_id"], created["style_id"], created["is_trial"]) == (1, 3, 1, False)
    stream, fields = redis.xadd.await_args.args
    assert stream == JOB_STREAM
    message = json.loads(fields[PAYLOAD_FIELD])
    assert (message["version"], message["job_id"], message["source_filename"]) == (2, 7, "a" * 32 + ".png")
    assert message["params"] == created["params"]
    assert message["params"]["base_model"] == "toon.safetensors"
    assert isinstance(message["params"]["seed"], int)
    assert (result.id, result.status, result.source_url) == (7, ImageTransformStatus.PENDING, _SOURCE_URL)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_enqueue_fails_will_still_return_pending_job() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    job_repo.get_owned_with_files = AsyncMock(return_value=_job())
    redis.xadd = AsyncMock(side_effect=RedisConnectionError("down"))

    result = await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    assert result.status == ImageTransformStatus.PENDING
    file_service.commit_or_cleanup.assert_awaited_once_with(3, _SOURCE_URL)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_response_read_fails_will_cleanup_and_neither_commit_nor_enqueue() -> None:
    """回傳內容在 commit 前組好；組裝失敗要清掉來源檔並 rollback，不可留下已建立卻回 500 的 Job。"""
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    job_repo.get_owned_with_files = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    file_service.cleanup_uncommitted_files.assert_awaited_once_with([_SOURCE_URL])
    file_service.commit_or_cleanup.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_valid_upload_will_build_response_before_commit() -> None:
    service, _, job_repo, file_service, _ = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    order: list[str] = []
    job_repo.get_owned_with_files = AsyncMock(side_effect=lambda *_: order.append("read") or _job())
    file_service.commit_or_cleanup = AsyncMock(side_effect=lambda *_: order.append("commit"))

    await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    assert order == ["read", "commit"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_job_insert_fails_will_cleanup_uploaded_file() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(side_effect=RuntimeError("insert failed"))

    with pytest.raises(RuntimeError):
        await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    file_service.cleanup_uncommitted_files.assert_awaited_once_with([_SOURCE_URL])
    file_service.commit_or_cleanup.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_inactive_or_missing_style_will_raise_not_found_without_upload() -> None:
    service, _, _, file_service, redis = _service()
    service.style_repo.get_not_deleted = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError, match="找不到該轉換風格"):
        await service.create_job(1, AsyncMock(spec=UploadFile), 99, _no_overrides())

    service.style_repo.get_not_deleted.assert_awaited_once_with(99, active_only=True)
    file_service._upload_file_uncommitted.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_user_overrides_will_apply_them_over_style_defaults() -> None:
    service, _, job_repo, file_service, _ = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    job_repo.get_owned_with_files = AsyncMock(return_value=_job())
    overrides = ImageTransformParamOverrides(strength=0.5, guidance_scale=6.0, seed=123)

    await service.create_job(1, AsyncMock(spec=UploadFile), 1, overrides)

    params = job_repo.create.await_args.args[0]["params"]
    assert (params["strength"], params["steps"], params["guidance_scale"], params["seed"]) == (0.5, 20, 6.0, 123)
    assert params["loras"] == [{"file": "food.safetensors", "scale": 0.8}]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_style_fixed_seed_and_no_override_will_use_style_seed() -> None:
    service, _, job_repo, file_service, _ = _service()
    service.style_repo.get_not_deleted = AsyncMock(return_value=_style(seed=42))
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    job_repo.get_owned_with_files = AsyncMock(return_value=_job())

    await service.create_job(1, AsyncMock(spec=UploadFile), 1, _no_overrides())

    assert job_repo.create.await_args.args[0]["params"]["seed"] == 42


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_trial_given_unavailable_models_will_raise_without_upload() -> None:
    service, _, _, file_service, redis = _service()
    service.inventory.ensure_available = AsyncMock(side_effect=BusinessError(message="伺服器上找不到主模型"))

    with pytest.raises(BusinessError, match="找不到主模型"):
        await service.create_trial(1, AsyncMock(spec=UploadFile), GenerationParams.model_validate(_STYLE_PARAMS))

    file_service._upload_file_uncommitted.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_trial_given_available_models_will_create_trial_job_without_style() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(return_value=_job())
    job_repo.get_owned_with_files = AsyncMock(return_value=_job())
    params = GenerationParams.model_validate({**_STYLE_PARAMS, "steps": 60, "seed": 9})

    await service.create_trial(1, AsyncMock(spec=UploadFile), params)

    created = job_repo.create.await_args.args[0]
    assert (created["style_id"], created["is_trial"]) == (None, True)
    assert (created["params"]["steps"], created["params"]["seed"]) == (60, 9)
    redis.xadd.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_options_given_active_styles_will_return_style_defaults_and_user_limits() -> None:
    service, _, _, _, _ = _service()
    service.style_repo.list_active = AsyncMock(return_value=[_style(seed=7)])

    options = await service.get_options()

    assert [(style.id, style.code, style.name) for style in options.styles] == [(1, "cartoon", "動畫風格")]
    defaults = options.styles[0].defaults
    assert (defaults.strength, defaults.steps, defaults.guidance_scale, defaults.seed) == (0.35, 20, 8.0, 7)
    assert (options.limits.strength.min, options.limits.strength.max) == (0.2, 0.6)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_job_given_not_owned_will_raise_not_found() -> None:
    service, _, job_repo, _, _ = _service()
    job_repo.get_owned_with_files = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError):
        await service.get_job(7, user_id=2)

    job_repo.get_owned_with_files.assert_awaited_once_with(7, 2)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_job_already_finished_will_discard_output_and_rollback() -> None:
    service, session, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job(status=ImageTransformStatus.FAILED))

    await service.apply_result(_result())

    session.rollback.assert_awaited_once()
    file_service.discard_unregistered_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
    file_service.register_generated_image_uncommitted.assert_not_awaited()
    job_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_deleted_job_will_discard_only_unregistered_output() -> None:
    service, session, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=None)

    await service.apply_result(_result())

    session.rollback.assert_awaited_once()
    file_service.discard_unregistered_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
    file_service.discard_generated_file.assert_not_awaited()
    file_service.register_generated_image_uncommitted.assert_not_awaited()
    job_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_job_already_succeeded_will_keep_output_and_rollback() -> None:
    service, session, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job(status=ImageTransformStatus.SUCCEEDED))

    await service.apply_result(_result())

    session.rollback.assert_awaited_once()
    file_service.discard_generated_file.assert_not_awaited()
    file_service.register_generated_image_uncommitted.assert_not_awaited()
    job_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_succeeded_will_register_file_and_mark_succeeded() -> None:
    service, _, job_repo, file_service, _ = _service()
    job = _job()
    job_repo.get_by_id_for_update = AsyncMock(return_value=job)
    result_file = SimpleNamespace(id=11, url="/v1/files/public/" + _OUTPUT_FILENAME)
    file_service.register_generated_image_uncommitted = AsyncMock(return_value=result_file)

    await service.apply_result(_result())

    file_service.register_generated_image_uncommitted.assert_awaited_once_with(1, _OUTPUT_FILENAME)
    update_data = job_repo.update_instance.await_args.args[1]
    assert (update_data["status"], update_data["result_file_id"]) == (ImageTransformStatus.SUCCEEDED, 11)
    assert update_data["completed_at"] is not None
    file_service.commit_or_cleanup.assert_awaited_once_with(11, result_file.url)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_invalid_output_file_will_mark_failed_and_discard() -> None:
    service, session, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job())
    file_service.register_generated_image_uncommitted = AsyncMock(side_effect=BusinessError(message="bad"))

    await service.apply_result(_result())

    file_service.discard_unregistered_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
    file_service.discard_generated_file.assert_not_awaited()
    update_data = job_repo.update_instance.await_args.args[1]
    assert update_data["status"] == ImageTransformStatus.FAILED
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_failed_with_long_error_will_truncate_and_mark_failed() -> None:
    service, session, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job())

    await service.apply_result(_result("failed", error="x" * (ERROR_MESSAGE_MAX_LENGTH + 100)))

    update_data = job_repo.update_instance.await_args.args[1]
    assert update_data["status"] == ImageTransformStatus.FAILED
    assert len(update_data["error_message"]) == ERROR_MESSAGE_MAX_LENGTH
    file_service.register_generated_image_uncommitted.assert_not_awaited()
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_fail_stale_jobs_given_queued_and_started_jobs_will_apply_separate_cutoffs() -> None:
    service, session, job_repo, _, _ = _service()
    job_repo.fail_unstarted_before = AsyncMock(return_value=1)
    job_repo.fail_started_before = AsyncMock(return_value=2)

    count = await service.fail_stale_jobs()

    assert count == 3
    queued = job_repo.fail_unstarted_before.await_args.kwargs
    started = job_repo.fail_started_before.await_args.kwargs
    assert queued["error_message"] == QUEUE_TIMEOUT_ERROR_MESSAGE
    assert queued["completed_at"] - queued["created_before"] == QUEUE_TIMEOUT
    assert started["error_message"] == TIMEOUT_ERROR_MESSAGE
    assert started["completed_at"] - started["started_before"] == PROCESSING_TIMEOUT
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_started_will_record_start_without_touching_status() -> None:
    service, session, job_repo, file_service, _ = _service()
    job_repo.mark_started = AsyncMock(return_value=True)

    await service.apply_result(_result("started"))

    job_repo.mark_started.assert_awaited_once()
    assert job_repo.mark_started.await_args.args[0] == 7
    job_repo.get_by_id_for_update.assert_not_awaited()
    job_repo.update_instance.assert_not_awaited()
    file_service.discard_generated_file.assert_not_awaited()
    session.commit.assert_awaited_once()


@pytest.mark.parametrize("failure", [DatabaseError(), asyncio.CancelledError()], ids=["db-error", "cancelled"])
@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_register_fails_before_commit_will_discard_output_and_reraise(
    failure: BaseException,
) -> None:
    """登記 FileResource 時 DB 失敗或被取消，worker 已寫出的結果檔要清掉，不留下無人認領的檔案。"""
    service, _, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job())
    file_service.register_generated_image_uncommitted = AsyncMock(side_effect=failure)

    with pytest.raises(type(failure)):
        await service.apply_result(_result())

    file_service.discard_unregistered_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
    file_service.discard_generated_file.assert_not_awaited()
    file_service.commit_or_cleanup.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_register_rejects_already_registered_file_will_keep_file_on_disk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """結果訊息指向已登記的檔案且登記失敗時，不得把該檔從磁碟刪除（FileResource 列仍在）。"""
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    (tmp_path / _OUTPUT_FILENAME).write_bytes(b"registered")
    file_repo = AsyncMock(spec=FileResourceRepository)
    file_repo.list_existing_urls.return_value = {f"{settings.API_V1_STR}/files/public/{_OUTPUT_FILENAME}"}
    real_file_service = FileService(AsyncMock(spec=AsyncSession), file_repo)
    real_file_service.register_generated_image_uncommitted = AsyncMock(side_effect=BusinessError(message="dup"))
    service, _, job_repo, _, _ = _service()
    service.file_service = real_file_service
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job())

    await service.apply_result(_result())

    assert (tmp_path / _OUTPUT_FILENAME).read_bytes() == b"registered"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_job_update_fails_before_commit_will_discard_output_and_reraise() -> None:
    service, _, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job())
    file_service.register_generated_image_uncommitted = AsyncMock(
        return_value=SimpleNamespace(id=11, url="/v1/files/public/" + _OUTPUT_FILENAME)
    )
    job_repo.update_instance = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await service.apply_result(_result())

    file_service.discard_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
    file_service.commit_or_cleanup.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_result_given_commit_fails_will_not_discard_again() -> None:
    """commit 階段的補償（含「其實已提交就保留檔案」的判斷）由 commit_or_cleanup 負責，這裡不可重複刪除。"""
    service, _, job_repo, file_service, _ = _service()
    job_repo.get_by_id_for_update = AsyncMock(return_value=_job())
    file_service.register_generated_image_uncommitted = AsyncMock(
        return_value=SimpleNamespace(id=11, url="/v1/files/public/" + _OUTPUT_FILENAME)
    )
    file_service.commit_or_cleanup = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await service.apply_result(_result())

    file_service.discard_generated_file.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_purge_unregistered_outputs_given_retention_will_delegate_to_file_service() -> None:
    service, _, _, file_service, _ = _service()
    file_service.purge_unregistered_generated_files = AsyncMock(return_value=2)

    removed = await service.purge_unregistered_outputs()

    assert removed == 2
    file_service.purge_unregistered_generated_files.assert_awaited_once_with(
        min_age_seconds=UNREGISTERED_OUTPUT_MIN_AGE.total_seconds()
    )
