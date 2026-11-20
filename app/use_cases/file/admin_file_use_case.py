from fastapi import UploadFile
from sqlalchemy.sql.elements import ColumnElement

from app.core.exceptions import AccessDeniedError, NotFoundError
from app.features.date_invite.repositories import DateLocationRepository
from app.features.file.models import FileResource
from app.features.file.repositories import AdminFileFilters, FileResourceRepository
from app.features.file.services import FileService
from app.features.fitness.repositories import ExerciseRepository
from app.features.image_transform.repositories import ImageTransformJobRepository
from app.features.note.repositories import NoteFileAttachmentRepository
from app.features.nutrition.repositories import FoodItemRepository
from app.features.shop.repositories import ProductImageRepository
from app.shared.base_schema import PageData
from app.shared.constants import FilePurpose
from app.use_cases.file.constants import ORPHAN_PURGE_GRACE
from app.use_cases.file.schemas import FileAdminSearchParams, FileResourceRead, PurgeOrphansResponse
from app.utils.date_utils import now_utc


class AdminFileUseCase:
    """跨 feature 聚合檔案綁定／孤兒狀態（note／food／exercise／date_invite 地點／圖片轉換 Job／商品圖片）；
    FileService 僅負責檔案生命週期。"""

    def __init__(  # noqa: PLR0913
        self,
        file_service: FileService,
        file_resource_repo: FileResourceRepository,
        note_attachment_repo: NoteFileAttachmentRepository,
        food_item_repo: FoodItemRepository,
        exercise_repo: ExerciseRepository,
        date_location_repo: DateLocationRepository,
        image_transform_job_repo: ImageTransformJobRepository,
        product_image_repo: ProductImageRepository,
    ) -> None:
        self.file_service = file_service
        self.file_resource_repo = file_resource_repo
        self.note_attachment_repo = note_attachment_repo
        self.food_item_repo = food_item_repo
        self.exercise_repo = exercise_repo
        self.date_location_repo = date_location_repo
        self.image_transform_job_repo = image_transform_job_repo
        self.product_image_repo = product_image_repo

    async def list_admin_files(self, params: FileAdminSearchParams) -> PageData[FileResourceRead]:
        """Admin 檔案列表：分頁 + 綁定狀態篩選。"""
        page_result = await self.file_resource_repo.paginate_admin_files(
            page=params.page,
            per_page=params.per_page,
            filters=AdminFileFilters(
                bound_status=params.bound_status,
                bound_exists=self._bound_exists_clauses(),
                user_id=None,
                keyword=params.keyword,
                media_type=params.media_type,
            ),
        )
        records = list(page_result.items)
        if params.bound_status == "bound":
            bound_ids = {record.id for record in records}
        elif params.bound_status == "orphan":
            bound_ids = set()
        else:
            bound_ids = await self._collect_bound_ids([record.id for record in records])
        return PageData.from_pagination(
            page_result,
            [self._to_read(record, bound_ids) for record in records],
        )

    async def upload_library_file(self, user_id: int, file: UploadFile) -> FileResourceRead:
        """Admin 上傳素材庫檔案；剛上傳必然尚未被任何內容引用，故 is_bound 恆為 False。"""
        record = await self.file_service.upload_library_file(user_id=user_id, file=file)
        return self._to_read(record, bound_ids=set())

    async def update_purpose(self, file_id: int, purpose: FilePurpose) -> FileResourceRead:
        """調整檔案用途，用於把既有孤兒檔收編為素材庫或退回一般附件。

        退回 attachment 會讓檔案重新落入孤兒判定；grace 以 created_at 計算，建立已超過 24 小時的檔案
        在下一次批次清除時就會被刪除，由呼叫端（UI）負責提醒。
        """
        record = await self.file_resource_repo.get_by_id_for_update(file_id)
        if not record:
            raise NotFoundError(message="找不到該檔案")
        await self.file_service.update_purpose(record, purpose)
        bound_ids = await self._collect_bound_ids([record.id])
        return self._to_read(record, bound_ids)

    async def delete_file(self, file_id: int, user_id: int | None = None) -> bool:
        """刪除單一檔案（磁碟 + DB）。user_id=None 時不限所有權（admin 用）。"""
        record = await self.file_resource_repo.get_by_id_for_update(file_id)
        if not record or (user_id is not None and record.user_id != user_id):
            raise NotFoundError(message="找不到該檔案，或無權限刪除")
        bound_ids = await self._collect_bound_ids([record.id])
        if record.id in bound_ids:
            raise AccessDeniedError(message="此檔案仍被使用中，請先從內容中移除後再刪除")
        await self.file_service.delete_file_records([record])
        return True

    async def purge_orphans(self, user_id: int | None = None) -> PurgeOrphansResponse:
        """清除超過grace的孤兒檔案；user_id=None時清除全站。"""
        created_before = now_utc() - ORPHAN_PURGE_GRACE
        orphans = await self.file_resource_repo.get_orphans(
            bound_exists=self._bound_exists_clauses(),
            created_before=created_before,
            user_id=user_id,
        )
        locked_orphans = await self._lock_still_unbound_records(orphans)
        result = await self.file_service.delete_file_records(locked_orphans)
        return PurgeOrphansResponse(deleted_count=result.deleted_count, failed_files=result.failed_urls)

    async def _collect_bound_ids(self, file_ids: list[int]) -> set[int]:
        """聚合各 owning feature 的批次 reference projection。"""
        if not file_ids:
            return set()
        bound: set[int] = set()
        bound.update(await self.note_attachment_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.food_item_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.exercise_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.date_location_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.image_transform_job_repo.list_referenced_file_ids(file_ids))
        bound.update(await self.product_image_repo.list_referenced_file_ids(file_ids))
        return bound

    def _bound_exists_clauses(self) -> list[ColumnElement[bool]]:
        """組裝 note／food／exercise／date_invite 地點／圖片轉換 Job／商品圖片對 FileResource.id 的 EXISTS 條件。"""
        file_id_col = FileResource.id
        return [
            self.note_attachment_repo.file_bound_exists(file_id_col),
            self.food_item_repo.file_bound_exists(file_id_col),
            self.exercise_repo.file_bound_exists(file_id_col),
            self.date_location_repo.file_bound_exists(file_id_col),
            self.image_transform_job_repo.file_bound_exists(file_id_col),
            self.product_image_repo.file_bound_exists(file_id_col),
        ]

    async def _lock_still_unbound_records(self, candidates: list[FileResource]) -> list[FileResource]:
        """鎖定後以最新狀態重驗清理資格：初選未加鎖，期間可能被收編為素材庫或新增引用。"""
        candidate_ids = sorted(record.id for record in candidates)
        locked = await self.file_resource_repo.get_by_ids_for_update(candidate_ids)
        still_orphan = [record for record in locked if record.purpose != FilePurpose.LIBRARY]
        bound_ids = await self._collect_bound_ids([record.id for record in still_orphan])
        return [record for record in still_orphan if record.id not in bound_ids]

    @staticmethod
    def _to_read(record: FileResource, bound_ids: set[int]) -> FileResourceRead:
        """組裝檔案列表 DTO；is_bound 由跨表引用查詢結果決定。"""
        return FileResourceRead(
            id=record.id,
            url=record.url,
            filename=record.filename,
            file_type=record.file_type,
            purpose=FilePurpose(record.purpose),
            created_at=record.created_at,
            is_bound=record.id in bound_ids,
        )
