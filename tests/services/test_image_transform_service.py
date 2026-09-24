# tests/services/test_image_transform_service.py
"""ImageTransformService 單元測試（建立 Job、排入佇列、worker 結果回寫與逾時掃描）。"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.file.services import FileService
from app.features.image_transform.constants import (
    ERROR_MESSAGE_MAX_LENGTH,
    JOB_STREAM,
    MAX_PENDING_JOBS_PER_USER,
    PAYLOAD_FIELD,
    TIMEOUT_ERROR_MESSAGE,
)
from app.features.image_transform.repositories import ImageTransformJobRepository
from app.features.image_transform.schemas.job_message_schema import ImageTransformResultMessage
from app.features.image_transform.services import ImageTransformService
from app.shared.constants import ImageTransformStatus, ImageTransformStyle

_SOURCE_URL = "/v1/files/public/" + "a" * 32 + ".png"
_OUTPUT_FILENAME = "b" * 32 + ".png"


def _job(
    *,
    job_id: int = 7,
    user_id: int = 1,
    status: ImageTransformStatus = ImageTransformStatus.PENDING,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=job_id,
        user_id=user_id,
        style=ImageTransformStyle.CARTOON,
        status=status,
        error_message=None,
        source_file=SimpleNamespace(url=_SOURCE_URL),
        result_file=None,
        created_at=datetime(2026, 9, 24, tzinfo=UTC),
        completed_at=None,
    )


def _service() -> tuple[ImageTransformService, AsyncMock, AsyncMock, AsyncMock, AsyncMock]:
    session = AsyncMock(spec=AsyncSession)
    job_repo = AsyncMock(spec=ImageTransformJobRepository)
    file_service = AsyncMock(spec=FileService)
    # spec mock 不會自動建立底線開頭的屬性；create_job 沿用既有 use case 呼叫此 uncommitted 方法
    file_service._upload_file_uncommitted = AsyncMock()
    redis = AsyncMock(spec=Redis)
    # redis-py 的 xadd 型別宣告為同步回傳 Awaitable，spec mock 會產生同步 MagicMock，需明確指定
    redis.xadd = AsyncMock()
    service = ImageTransformService(session=session, job_repo=job_repo, file_service=file_service, redis=redis)
    return service, session, job_repo, file_service, redis


def _result(status: str = "succeeded", **overrides: object) -> ImageTransformResultMessage:
    data: dict[str, object] = {"version": 1, "job_id": 7, "status": status}
    if status == "succeeded":
        data["output_filename"] = _OUTPUT_FILENAME
    data.update(overrides)
    return ImageTransformResultMessage.model_validate(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_pending_limit_reached_will_raise_without_upload() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=MAX_PENDING_JOBS_PER_USER)

    with pytest.raises(BusinessError, match="同時處理中的圖片"):
        await service.create_job(1, AsyncMock(spec=UploadFile), ImageTransformStyle.CARTOON)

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

    result = await service.create_job(1, AsyncMock(spec=UploadFile), ImageTransformStyle.CARTOON)

    assert call_order == ["commit", "xadd"]
    job_repo.create.assert_awaited_once_with({"user_id": 1, "source_file_id": 3, "style": ImageTransformStyle.CARTOON})
    stream, fields = redis.xadd.await_args.args
    assert stream == JOB_STREAM
    assert json.loads(fields[PAYLOAD_FIELD]) == {
        "version": 1,
        "job_id": 7,
        "source_filename": "a" * 32 + ".png",
        "style": "cartoon",
    }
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

    result = await service.create_job(1, AsyncMock(spec=UploadFile), ImageTransformStyle.CARTOON)

    assert result.status == ImageTransformStatus.PENDING
    file_service.commit_or_cleanup.assert_awaited_once_with(3, _SOURCE_URL)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_job_given_job_insert_fails_will_cleanup_uploaded_file() -> None:
    service, _, job_repo, file_service, redis = _service()
    job_repo.count_pending_by_user = AsyncMock(return_value=0)
    file_service._upload_file_uncommitted = AsyncMock(return_value=SimpleNamespace(id=3, url=_SOURCE_URL))
    job_repo.create = AsyncMock(side_effect=RuntimeError("insert failed"))

    with pytest.raises(RuntimeError):
        await service.create_job(1, AsyncMock(spec=UploadFile), ImageTransformStyle.CARTOON)

    file_service.cleanup_uncommitted_files.assert_awaited_once_with([_SOURCE_URL])
    file_service.commit_or_cleanup.assert_not_awaited()
    redis.xadd.assert_not_awaited()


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
    file_service.discard_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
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

    file_service.discard_generated_file.assert_awaited_once_with(_OUTPUT_FILENAME)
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
async def test_fail_stale_jobs_given_stale_pending_will_mark_failed_and_commit() -> None:
    service, session, job_repo, _, _ = _service()
    job_repo.fail_stale_pending = AsyncMock(return_value=2)

    count = await service.fail_stale_jobs()

    assert count == 2
    kwargs = job_repo.fail_stale_pending.await_args.kwargs
    assert kwargs["error_message"] == TIMEOUT_ERROR_MESSAGE
    assert kwargs["created_before"] < kwargs["completed_at"]
    session.commit.assert_awaited_once()
