from fastapi import UploadFile
from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, FileStorageError, NotFoundError
from app.features.file.services import FileService
from app.features.image_transform.constants import (
    ERROR_MESSAGE_MAX_LENGTH,
    JOB_STREAM,
    JOB_TIMEOUT,
    MAX_PENDING_JOBS_PER_USER,
    PAYLOAD_FIELD,
    TIMEOUT_ERROR_MESSAGE,
)
from app.features.image_transform.models import ImageTransformJob
from app.features.image_transform.repositories import ImageTransformJobRepository
from app.features.image_transform.schemas.image_transform_schema import ImageTransformListParams, ImageTransformRead
from app.features.image_transform.schemas.job_message_schema import (
    ImageTransformJobMessage,
    ImageTransformResultMessage,
)
from app.shared.base_schema import PageData
from app.shared.constants import ImageTransformStatus, ImageTransformStyle
from app.utils.date_utils import now_utc

# Job Stream 長度上限（近似裁切）；pending 上限讓實際積壓遠小於此值，只防止 Stream 無限成長
_JOB_STREAM_MAXLEN = 10_000
_DEFAULT_FAILED_MESSAGE = "圖片轉換失敗"
_INVALID_RESULT_MESSAGE = "轉換結果無效，請重新上傳"


class ImageTransformService:
    def __init__(
        self,
        session: AsyncSession,
        job_repo: ImageTransformJobRepository,
        file_service: FileService,
        redis: Redis,
    ) -> None:
        self.session = session
        self.job_repo = job_repo
        self.file_service = file_service
        self.redis = redis

    async def create_job(self, user_id: int, file: UploadFile, style: ImageTransformStyle) -> ImageTransformRead:
        """上傳原圖並建立 pending Job；commit 後才排入 worker 佇列，確保 worker 讀得到 Job 與原圖。"""
        pending_count = await self.job_repo.count_pending_by_user(user_id)
        if pending_count >= MAX_PENDING_JOBS_PER_USER:
            raise BusinessError(message=f"同時處理中的圖片最多 {MAX_PENDING_JOBS_PER_USER} 張，請等待完成後再上傳")

        source = await self.file_service._upload_file_uncommitted(user_id=user_id, file=file)
        try:
            job = await self.job_repo.create({"user_id": user_id, "source_file_id": source.id, "style": style})
        except BaseException:
            await self.file_service.cleanup_uncommitted_files([source.url])
            raise
        await self.file_service.commit_or_cleanup(source.id, source.url)
        await self._enqueue(job.id, source.url, style)
        return await self.get_job(job.id, user_id)

    async def get_job(self, job_id: int, user_id: int) -> ImageTransformRead:
        job = await self.job_repo.get_owned_with_files(job_id, user_id)
        if job is None:
            raise NotFoundError(message="找不到該圖片轉換紀錄")
        return ImageTransformRead.from_job(job)

    async def list_jobs(self, user_id: int, params: ImageTransformListParams) -> PageData[ImageTransformRead]:
        page_result = await self.job_repo.paginate_by_user(user_id, page=params.page, per_page=params.per_page)
        return PageData.from_pagination(page_result, [ImageTransformRead.from_job(job) for job in page_result.items])

    async def apply_result(self, message: ImageTransformResultMessage) -> None:
        """回寫 worker 結果；Job 不存在或已非 pending（重複投遞、已逾時）時丟棄產出檔並略過。"""
        job = await self.job_repo.get_by_id_for_update(message.job_id)
        if job is None or job.status != ImageTransformStatus.PENDING:
            await self.session.rollback()
            logger.bind(job_id=message.job_id).warning("圖片轉換結果對應的 Job 不存在或已結束，略過")
            await self._discard_output(message)
            return

        if message.status == "succeeded" and message.output_filename:
            await self._complete_succeeded(job, message.output_filename)
            return
        await self._mark_failed(job, message.error or _DEFAULT_FAILED_MESSAGE)
        await self.session.commit()

    async def fail_stale_jobs(self) -> int:
        """把逾時仍為 pending 的 Job 標記為 failed；回傳更新筆數。"""
        now = now_utc()
        count = await self.job_repo.fail_stale_pending(
            created_before=now - JOB_TIMEOUT,
            error_message=TIMEOUT_ERROR_MESSAGE,
            completed_at=now,
        )
        await self.session.commit()
        return count

    # ─────────────────────────────────────────────────────────────────────────────
    async def _enqueue(self, job_id: int, source_url: str, style: ImageTransformStyle) -> None:
        """排入 worker 佇列；失敗只記錄，Job 維持 pending，由逾時掃描標記為 failed。

        此時 Job 與原圖已 commit，不能再讓 request 失敗而讓 client 誤以為沒有建立。
        """
        message = ImageTransformJobMessage(
            job_id=job_id,
            source_filename=source_url.rsplit("/", 1)[-1],
            style=style,
        )
        try:
            await self.redis.xadd(
                JOB_STREAM,
                {PAYLOAD_FIELD: message.model_dump_json()},
                maxlen=_JOB_STREAM_MAXLEN,
                approximate=True,
            )
        except RedisError as error:
            logger.bind(job_id=job_id, exception_type=type(error).__name__).error(
                "圖片轉換 Job 排入佇列失敗，將由逾時掃描標記為 failed"
            )

    async def _complete_succeeded(self, job: ImageTransformJob, output_filename: str) -> None:
        """登記結果圖並把 Job 標記為 succeeded；結果檔驗證失敗改標記 failed 並丟棄檔案。"""
        try:
            result_file = await self.file_service.register_generated_image_uncommitted(job.user_id, output_filename)
        except (BusinessError, NotFoundError, FileStorageError) as error:
            logger.bind(job_id=job.id, exception_type=type(error).__name__).warning("worker 產出檔驗證失敗")
            await self.file_service.discard_generated_file(output_filename)
            await self._mark_failed(job, _INVALID_RESULT_MESSAGE)
            await self.session.commit()
            return
        await self.job_repo.update_instance(
            job,
            {
                "status": ImageTransformStatus.SUCCEEDED,
                "result_file_id": result_file.id,
                "error_message": None,
                "completed_at": now_utc(),
            },
        )
        await self.file_service.commit_or_cleanup(result_file.id, result_file.url)

    async def _mark_failed(self, job: ImageTransformJob, error_message: str) -> None:
        await self.job_repo.update_instance(
            job,
            {
                "status": ImageTransformStatus.FAILED,
                "error_message": error_message[:ERROR_MESSAGE_MAX_LENGTH],
                "completed_at": now_utc(),
            },
        )

    async def _discard_output(self, message: ImageTransformResultMessage) -> None:
        if message.output_filename:
            await self.file_service.discard_generated_file(message.output_filename)
