from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.features.date_invite.repositories import DateLocationRepository
from app.features.file.repositories import FileResourceRepository
from app.features.file.services import FileService
from app.features.fitness.repositories import ExerciseRepository
from app.features.image_transform.repositories import ImageTransformJobRepository
from app.features.note.repositories import NoteFileAttachmentRepository
from app.features.nutrition.repositories import FoodItemRepository
from app.shared.constants import FilePurpose, ImageTransformStatus


class DeleteImageTransformUseCase:
    """刪除已結束的 Job，並清除未被其他內容引用的原圖與結果圖。"""

    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        job_repo: ImageTransformJobRepository,
        file_repo: FileResourceRepository,
        file_service: FileService,
        note_attachment_repo: NoteFileAttachmentRepository,
        food_item_repo: FoodItemRepository,
        exercise_repo: ExerciseRepository,
        date_location_repo: DateLocationRepository,
    ) -> None:
        self.session = session
        self.job_repo = job_repo
        self.file_repo = file_repo
        self.file_service = file_service
        self.note_attachment_repo = note_attachment_repo
        self.food_item_repo = food_item_repo
        self.exercise_repo = exercise_repo
        self.date_location_repo = date_location_repo

    async def execute(self, job_id: int, user_id: int) -> bool:
        job = await self.job_repo.get_owned_for_update(job_id, user_id)
        if job is None:
            raise NotFoundError(message="找不到該圖片轉換紀錄")
        if job.status == ImageTransformStatus.PENDING:
            raise ConflictError(message="圖片仍在排隊或處理中，請等待完成後再刪除")

        file_ids = sorted({file_id for file_id in (job.source_file_id, job.result_file_id) if file_id is not None})
        records = await self.file_repo.get_by_ids_for_update(file_ids)
        bound_ids = await self._collect_other_bound_ids(file_ids, job_id)
        disposable = [
            record
            for record in records
            if record.user_id == user_id and record.purpose == FilePurpose.ATTACHMENT and record.id not in bound_ids
        ]
        disposable_ids = [record.id for record in disposable]
        disk_urls = [record.url for record in disposable]
        await self.job_repo.delete(job.id)
        await self.file_repo.delete_by_ids(disposable_ids)
        await self.session.commit()
        await self.file_service.delete_from_disk(disk_urls)
        return True

    # ─────────────────────────────────────────────────────────────────────────────
    async def _collect_other_bound_ids(self, file_ids: list[int], job_id: int) -> set[int]:
        """在同一 session 依序檢查其他內容的引用；寫入前完成所有清理資格檢查。"""
        if not file_ids:
            return set()
        bound = await self.job_repo.list_referenced_file_ids(file_ids, exclude_job_id=job_id)
        bound.update(await self.note_attachment_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.food_item_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.exercise_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.date_location_repo.list_referenced_file_ids(file_ids))
        return bound
