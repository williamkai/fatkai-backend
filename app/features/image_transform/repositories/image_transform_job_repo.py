from datetime import datetime
from typing import cast

from sqlalchemy import ColumnElement, SQLColumnExpression, exists, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.features.image_transform.constants import JOB_CREATE_LOCK_NAMESPACE
from app.features.image_transform.models import ImageTransformJob
from app.shared.base_repository import BaseRepository
from app.shared.constants import ImageTransformStatus
from app.shared.types import LoaderOptions, PaginationResult


class ImageTransformJobRepository(BaseRepository[ImageTransformJob]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=ImageTransformJob, db=db)

    async def get_owned_with_files(self, job_id: int, user_id: int) -> ImageTransformJob | None:
        """依 owner 取得 Job，並載入風格、原圖與結果圖供組回應。"""
        stmt = (
            select(self.model)
            .where(self.model.id == job_id, self.model.user_id == user_id)
            .options(*self._with_files_opts())
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_id_for_update(self, job_id: int) -> ImageTransformJob | None:
        """鎖定 Job 列並強制重讀最新狀態；供 worker 結果回寫時避免重複處理。"""
        stmt = (
            select(self.model)
            .where(self.model.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_owned_for_update(self, job_id: int, user_id: int) -> ImageTransformJob | None:
        """依 owner 鎖定 Job，與結果回寫共用列鎖，避免刪除時狀態改變。"""
        conditions = [self.model.id == job_id, self.model.user_id == user_id]
        stmt = select(self.model).where(*conditions).with_for_update().execution_options(populate_existing=True)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def paginate_by_user(self, user_id: int, page: int, per_page: int) -> PaginationResult[ImageTransformJob]:
        """使用者自己的 Job 列表，新到舊排序。"""
        stmt = (
            select(self.model)
            .where(self.model.user_id == user_id)
            .options(*self._with_files_opts())
            .order_by(self.model.created_at.desc())
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def lock_user_job_creation(self, user_id: int) -> None:
        """取得 per-user 的交易層 advisory lock（commit／rollback 時自動釋放）。

        「pending 計數 → 建立 Job」是 check-then-act；沒有鎖時併發請求都會看到小於上限而各自建立。
        """
        await self.db.execute(select(func.pg_advisory_xact_lock(JOB_CREATE_LOCK_NAMESPACE, user_id)))

    async def count_pending_by_user(self, user_id: int) -> int:
        """使用者目前 pending 的 Job 數量，供建立前的同時上限檢查。"""
        stmt = (
            select(func.count())
            .select_from(self.model)
            .where(self.model.user_id == user_id, self.model.status == ImageTransformStatus.PENDING)
        )
        return int((await self.db.execute(stmt)).scalar() or 0)

    async def mark_started(self, job_id: int, started_at: datetime) -> bool:
        """worker 回報開始處理；只更新仍為 pending 且尚未開始的 Job，重複或遲到的訊息不會覆寫。"""
        conditions = [
            self.model.id == job_id,
            self.model.status == ImageTransformStatus.PENDING,
            self.model.started_at.is_(None),
        ]
        stmt = update(self.model).where(*conditions).values(started_at=started_at)
        result = await self.db.execute(stmt)
        return cast(CursorResult, result).rowcount > 0

    async def fail_unstarted_before(
        self, *, created_before: datetime, error_message: str, completed_at: datetime
    ) -> int:
        """把建立時間早於 cutoff 仍未開始處理的 pending Job 批次標記為 failed；回傳更新筆數。"""
        conditions = [self.model.started_at.is_(None), self.model.created_at < created_before]
        return await self._fail_pending(conditions, error_message=error_message, completed_at=completed_at)

    async def fail_started_before(self, *, started_before: datetime, error_message: str, completed_at: datetime) -> int:
        """把開始處理時間早於 cutoff 仍為 pending 的 Job 批次標記為 failed；回傳更新筆數。"""
        conditions = [self.model.started_at < started_before]
        return await self._fail_pending(conditions, error_message=error_message, completed_at=completed_at)

    async def list_referenced_file_ids(self, file_ids: list[int], *, exclude_job_id: int | None = None) -> set[int]:
        """回傳被 Job 引用的 FileResource ID；刪除前可排除即將刪除的 Job。"""
        if not file_ids:
            return set()
        conditions = [or_(self.model.source_file_id.in_(file_ids), self.model.result_file_id.in_(file_ids))]
        if exclude_job_id is not None:
            conditions.append(self.model.id != exclude_job_id)
        stmt = select(self.model.source_file_id, self.model.result_file_id).where(*conditions)
        rows = (await self.db.execute(stmt)).all()
        referenced = {file_id for row in rows for file_id in row if file_id is not None}
        return referenced & set(file_ids)

    @staticmethod
    def file_bound_exists(file_id_column: SQLColumnExpression[int]) -> ColumnElement[bool]:
        """Job 的原圖或結果圖是否引用該 FileResource.id 的 EXISTS 條件。"""
        return exists().where(
            or_(
                ImageTransformJob.source_file_id == file_id_column,
                ImageTransformJob.result_file_id == file_id_column,
            )
        )

    # ─────────────────────────────────────────────────────────────────────────────
    async def _fail_pending(
        self, conditions: list[ColumnElement[bool]], *, error_message: str, completed_at: datetime
    ) -> int:
        stmt = (
            update(self.model)
            .where(self.model.status == ImageTransformStatus.PENDING, *conditions)
            .values(status=ImageTransformStatus.FAILED, error_message=error_message, completed_at=completed_at)
        )
        result = await self.db.execute(stmt)
        return cast(CursorResult, result).rowcount

    @staticmethod
    def _with_files_opts() -> LoaderOptions:
        return (
            joinedload(ImageTransformJob.style),
            joinedload(ImageTransformJob.source_file),
            joinedload(ImageTransformJob.result_file),
        )
