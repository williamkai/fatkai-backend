import secrets

from fastapi import UploadFile
from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, FileStorageError, NotFoundError
from app.features.file.services import FileService
from app.features.file.services.file_service import IMAGE_TRANSFORM_SOURCE_POLICY
from app.features.image_transform.constants import (
    ERROR_MESSAGE_MAX_LENGTH,
    JOB_STREAM,
    MAX_PENDING_JOBS_PER_USER,
    MAX_SEED,
    PAYLOAD_FIELD,
    PROCESSING_TIMEOUT,
    QUEUE_TIMEOUT,
    QUEUE_TIMEOUT_ERROR_MESSAGE,
    TIMEOUT_ERROR_MESSAGE,
    UNREGISTERED_OUTPUT_MIN_AGE,
    USER_GUIDANCE_SCALE_MAX,
    USER_GUIDANCE_SCALE_MIN,
    USER_GUIDANCE_SCALE_STEP,
    USER_STEPS_MAX,
    USER_STEPS_MIN,
    USER_STRENGTH_MAX,
    USER_STRENGTH_MIN,
    USER_STRENGTH_STEP,
)
from app.features.image_transform.model_inventory import ModelInventoryReader
from app.features.image_transform.models import ImageTransformJob, ImageTransformStyle
from app.features.image_transform.repositories import ImageTransformJobRepository, ImageTransformStyleRepository
from app.features.image_transform.schemas.generation_params_schema import GenerationParams, ResolvedGenerationParams
from app.features.image_transform.schemas.image_transform_schema import (
    ImageTransformLimits,
    ImageTransformListParams,
    ImageTransformOptions,
    ImageTransformParamOverrides,
    ImageTransformRead,
    NumberRange,
    StyleDefaults,
    StyleOption,
)
from app.features.image_transform.schemas.job_message_schema import (
    ImageTransformJobMessage,
    ImageTransformResultMessage,
)
from app.shared.base_schema import PageData
from app.shared.constants import ImageTransformStatus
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
        style_repo: ImageTransformStyleRepository,
        file_service: FileService,
        redis: Redis,
    ) -> None:
        self.session = session
        self.job_repo = job_repo
        self.style_repo = style_repo
        self.file_service = file_service
        self.redis = redis
        self.inventory = ModelInventoryReader(redis)

    async def get_options(self) -> ImageTransformOptions:
        """一般使用者可選的風格與可調整參數範圍。"""
        styles = await self.style_repo.list_active()
        return ImageTransformOptions(styles=[_style_option(style) for style in styles], limits=_USER_LIMITS)

    async def create_job(
        self, user_id: int, file: UploadFile, style_id: int, overrides: ImageTransformParamOverrides
    ) -> ImageTransformRead:
        """以風格預設值加上使用者覆寫的參數建立 Job。"""
        style = await self.style_repo.get_not_deleted(style_id, active_only=True)
        if style is None:
            raise NotFoundError(message="找不到該轉換風格，可能已停用")
        params = _resolve_user_params(GenerationParams.model_validate(style.params), overrides)
        return await self._create_and_enqueue(user_id, file, params, style_id=style.id)

    async def create_trial(self, user_id: int, file: UploadFile, params: GenerationParams) -> ImageTransformRead:
        """管理員以任意合法參數試跑；模型檔必須在 worker 回報的清單中。"""
        await self.inventory.ensure_available(params)
        return await self._create_and_enqueue(user_id, file, _resolve_seed(params, None), style_id=None)

    async def get_job(self, job_id: int, user_id: int) -> ImageTransformRead:
        job = await self.job_repo.get_owned_with_files(job_id, user_id)
        if job is None:
            raise NotFoundError(message="找不到該圖片轉換紀錄")
        return ImageTransformRead.from_job(job)

    async def list_jobs(self, user_id: int, params: ImageTransformListParams) -> PageData[ImageTransformRead]:
        page_result = await self.job_repo.paginate_by_user(user_id, page=params.page, per_page=params.per_page)
        return PageData.from_pagination(page_result, [ImageTransformRead.from_job(job) for job in page_result.items])

    async def apply_result(self, message: ImageTransformResultMessage) -> None:
        """回寫 worker 結果；Job 不存在或已非 pending（重複投遞、已逾時）時丟棄產出檔並略過。

        started 只記錄開始處理時間（處理逾時由此起算），Job 仍為 pending。
        """
        if message.status == "started":
            await self.job_repo.mark_started(message.job_id, now_utc())
            await self.session.commit()
            return
        job = await self.job_repo.get_by_id_for_update(message.job_id)
        if job is None or job.status != ImageTransformStatus.PENDING:
            already_succeeded = job is not None and job.status == ImageTransformStatus.SUCCEEDED
            await self.session.rollback()
            logger.bind(job_id=message.job_id).warning("圖片轉換結果對應的 Job 不存在或已結束，略過")
            # 已成功的 Job 其結果檔已登記為 FileResource，重送不得刪檔；異名殘檔交給 purge 清除
            if not already_succeeded:
                await self._discard_output(message)
            return

        if message.status == "succeeded" and message.output_filename:
            await self._complete_succeeded(job, message.output_filename)
            return
        await self._mark_failed(job, message.error or _DEFAULT_FAILED_MESSAGE)
        await self.session.commit()

    async def fail_stale_jobs(self) -> int:
        """把逾時仍為 pending 的 Job 標記為 failed；回傳更新筆數。

        排隊逾時自建立起算、只套用在尚未開始的 Job；處理逾時自 worker 回報開始起算。兩段分開，
        worker 忙碌時排隊中的 Job 不會因前面的 Job 太久而連鎖逾時。
        """
        now = now_utc()
        queued = await self.job_repo.fail_unstarted_before(
            created_before=now - QUEUE_TIMEOUT, error_message=QUEUE_TIMEOUT_ERROR_MESSAGE, completed_at=now
        )
        processing = await self.job_repo.fail_started_before(
            started_before=now - PROCESSING_TIMEOUT, error_message=TIMEOUT_ERROR_MESSAGE, completed_at=now
        )
        await self.session.commit()
        return queued + processing

    async def purge_unregistered_outputs(self) -> int:
        """清除 uploads 內沒有 FileResource 記錄的殘留 worker 產出檔與暫存檔，回傳刪除筆數。"""
        return await self.file_service.purge_unregistered_generated_files(
            min_age_seconds=UNREGISTERED_OUTPUT_MIN_AGE.total_seconds()
        )

    # ─────────────────────────────────────────────────────────────────────────────
    async def _create_and_enqueue(
        self, user_id: int, file: UploadFile, params: ResolvedGenerationParams, *, style_id: int | None
    ) -> ImageTransformRead:
        """上傳原圖並建立 pending Job；commit 後才排入 worker 佇列，確保 worker 讀得到 Job 與原圖。"""
        # 先序列化同一使用者的建立流程再計數，否則併發請求會同時通過上限檢查；鎖在 commit／rollback 時釋放
        await self.job_repo.lock_user_job_creation(user_id)
        pending_count = await self.job_repo.count_pending_by_user(user_id)
        if pending_count >= MAX_PENDING_JOBS_PER_USER:
            raise BusinessError(message=f"同時處理中的圖片最多 {MAX_PENDING_JOBS_PER_USER} 張，請等待完成後再上傳")

        source = await self.file_service._upload_file_uncommitted(
            user_id=user_id, file=file, policy=IMAGE_TRANSFORM_SOURCE_POLICY
        )
        try:
            job = await self.job_repo.create(
                {
                    "user_id": user_id,
                    "source_file_id": source.id,
                    "style_id": style_id,
                    "is_trial": style_id is None,
                    "params": params.model_dump(),
                }
            )
            # commit 前先組好回傳內容：組裝失敗走 rollback，不會留下已建立、已排入佇列卻回 500 的 Job
            response = await self.get_job(job.id, user_id)
        except BaseException:
            await self.file_service.cleanup_uncommitted_files([source.url])
            raise
        await self.file_service.commit_or_cleanup(source.id, source.url)
        await self._enqueue(job.id, source.url, params)
        return response

    async def _enqueue(self, job_id: int, source_url: str, params: ResolvedGenerationParams) -> None:
        """排入 worker 佇列；失敗只記錄，Job 維持 pending，由逾時掃描標記為 failed。

        此時 Job 與原圖已 commit，不能再讓 request 失敗而讓 client 誤以為沒有建立。
        """
        message = ImageTransformJobMessage(
            job_id=job_id,
            source_filename=source_url.rsplit("/", 1)[-1],
            params=params,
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
        """登記結果圖並把 Job 標記為 succeeded；結果檔驗證失敗改標記 failed 並丟棄檔案。

        commit 前的任何失敗（含 DB 錯誤、被取消）都要丟棄 worker 已寫出的結果檔，否則磁碟留下沒有
        FileResource 指向的檔案；commit 階段的補償交給 commit_or_cleanup，這裡不可重複刪除。
        """
        try:
            result_file = await self.file_service.register_generated_image_uncommitted(job.user_id, output_filename)
        except (BusinessError, NotFoundError, FileStorageError) as error:
            logger.bind(job_id=job.id, exception_type=type(error).__name__).warning("worker 產出檔驗證失敗")
            # 檔名來自結果訊息，可能指向已登記的檔案，只能刪除確定未登記者
            await self.file_service.discard_unregistered_generated_file(output_filename)
            await self._mark_failed(job, _INVALID_RESULT_MESSAGE)
            await self.session.commit()
            return
        except BaseException:
            await self.file_service.discard_unregistered_generated_file(output_filename)
            raise
        try:
            await self.job_repo.update_instance(
                job,
                {
                    "status": ImageTransformStatus.SUCCEEDED,
                    "result_file_id": result_file.id,
                    "error_message": None,
                    "completed_at": now_utc(),
                },
            )
        except BaseException:
            await self.file_service.discard_generated_file(output_filename)
            raise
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
            await self.file_service.discard_unregistered_generated_file(message.output_filename)


# ─────────────────────────────────────────────────────────────────────────────

_USER_LIMITS = ImageTransformLimits(
    strength=NumberRange(min=USER_STRENGTH_MIN, max=USER_STRENGTH_MAX, step=USER_STRENGTH_STEP),
    steps=NumberRange(min=USER_STEPS_MIN, max=USER_STEPS_MAX, step=1),
    guidance_scale=NumberRange(min=USER_GUIDANCE_SCALE_MIN, max=USER_GUIDANCE_SCALE_MAX, step=USER_GUIDANCE_SCALE_STEP),
    seed=NumberRange(min=0, max=MAX_SEED, step=1),
)


def _style_option(style: ImageTransformStyle) -> StyleOption:
    params = GenerationParams.model_validate(style.params)
    return StyleOption(
        id=style.id,
        code=style.code,
        name=style.name,
        description=style.description,
        defaults=StyleDefaults(
            strength=params.strength, steps=params.steps, guidance_scale=params.guidance_scale, seed=params.seed
        ),
    )


def _resolve_user_params(base: GenerationParams, overrides: ImageTransformParamOverrides) -> ResolvedGenerationParams:
    """風格參數套用使用者覆寫值（範圍已在表單層驗證），並決定實際 seed。"""
    updates = overrides.model_dump(exclude_none=True, exclude={"seed"})
    merged = GenerationParams.model_validate({**base.model_dump(), **updates})
    return _resolve_seed(merged, overrides.seed)


def _resolve_seed(params: GenerationParams, override: int | None) -> ResolvedGenerationParams:
    """seed 優先序：使用者指定 > 參數預設 > 隨機；結果存入 Job 快照，可重現同一張結果。"""
    seed = override if override is not None else params.seed
    if seed is None:
        seed = secrets.randbelow(MAX_SEED + 1)
    return ResolvedGenerationParams.model_validate({**params.model_dump(), "seed": seed})
