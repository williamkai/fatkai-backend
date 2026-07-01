from typing import cast

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.file.models import FileResource
from app.features.fitness.models.exercise import Exercise
from app.features.note.models.note_file_attachment import NoteFileAttachment
from app.features.nutrition.models.food_item import FoodItem
from app.shared.base_repository import BaseRepository
from app.shared.constants import UNBOUND_RESOURCE_ID
from app.shared.types import PaginationResult


class FileResourceRepository(BaseRepository[FileResource]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=FileResource, db=db)

    async def get_by_urls(self, urls: list[str]) -> list[FileResource]:
        """依 URL 清單查詢檔案記錄。"""
        if not urls:
            return []
        result = await self.db.execute(select(self.model).where(self.model.url.in_(urls)))
        return list(result.scalars().all())

    async def get_by_user_and_urls(self, user_id: int, urls: list[str]) -> list[FileResource]:
        """依 URL 清單查詢指定使用者上傳的檔案記錄。"""
        if not urls:
            return []
        stmt = select(self.model).where(self.model.user_id == user_id, self.model.url.in_(urls))
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_all(self, user_id: int | None = None) -> list[FileResource]:
        """取得檔案記錄。user_id=None 時回傳全部（admin 用），否則只回傳該使用者的。"""
        stmt = select(self.model).order_by(self.model.created_at.desc())
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def paginate_admin_files(
        self,
        *,
        page: int,
        per_page: int,
        bound_status: str = "all",
        user_id: int | None = None,
    ) -> PaginationResult[FileResource]:
        """Admin 檔案列表：分頁 + 綁定狀態篩選。"""
        note_bound, food_bound, exercise_bound = self._bound_exists_subqueries()
        stmt = select(self.model).order_by(self.model.created_at.desc())
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        if bound_status == "orphan":
            stmt = stmt.where(~note_bound, ~food_bound, ~exercise_bound)
        elif bound_status == "bound":
            stmt = stmt.where(or_(note_bound, food_bound, exercise_bound))
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_bound_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被 note_file_attachments / food_items / exercises 引用的 file id 集合。"""
        if not file_ids:
            return set()

        bound: set[int] = set()

        note_stmt = select(NoteFileAttachment.file_resource_id).where(NoteFileAttachment.file_resource_id.in_(file_ids))
        note_result = await self.db.execute(note_stmt)
        bound.update(note_result.scalars().all())

        food_stmt = select(FoodItem.image_file_id).where(
            FoodItem.image_file_id.in_(file_ids),
            FoodItem.image_file_id.is_not(None),
        )
        food_result = await self.db.execute(food_stmt)
        bound.update(row for row in food_result.scalars().all() if row is not None)

        exercise_stmt = select(Exercise.image_file_id).where(
            Exercise.image_file_id.in_(file_ids),
            Exercise.image_file_id.is_not(None),
        )
        exercise_result = await self.db.execute(exercise_stmt)
        bound.update(row for row in exercise_result.scalars().all() if row is not None)

        return bound

    async def get_orphans(self, user_id: int | None = None) -> list[FileResource]:
        """取得孤兒（未被 note／food／exercise 引用）檔案記錄。user_id=None 時回傳全部（admin 用）。"""
        note_bound, food_bound, exercise_bound = self._bound_exists_subqueries()
        stmt = (
            select(self.model).where(~note_bound, ~food_bound, ~exercise_bound).order_by(self.model.created_at.desc())
        )
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id_and_user(self, file_id: int, user_id: int | None = None) -> FileResource | None:
        """依 ID 查詢；user_id=None 時不限所有權（admin 用）。"""
        stmt = select(self.model).where(self.model.id == file_id)
        if user_id is not None:
            stmt = stmt.where(self.model.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def delete_by_ids(self, ids: list[int]) -> int:
        """依 ID 清單刪除檔案記錄，回傳刪除筆數。"""
        if not ids:
            return 0
        result = await self.db.execute(delete(self.model).where(self.model.id.in_(ids)))
        return cast(CursorResult, result).rowcount

    async def bind_resources(self, user_id: int, urls: list[str], resource_type: str, resource_id: int) -> int:
        """
        將「暫存狀態 (resource_id=0)」的圖片，正式綁定到建立好的筆記/文章上
        """
        if not urls:
            return 0

        stmt = (
            update(self.model)
            .where(
                self.model.user_id == user_id,
                self.model.url.in_(urls),
                self.model.resource_id == UNBOUND_RESOURCE_ID,
            )
            .values(resource_type=resource_type, resource_id=resource_id)
        )
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return cast(CursorResult, result).rowcount

    async def unbind_resources(self, urls: list[str], resource_type: str, resource_id: int) -> int:
        """
        將指定 URLs 的圖片從資源解綁，恢復為暫存狀態 (resource_id=UNBOUND_RESOURCE_ID)
        resource_type 保留不清除，與 bind_resources 以 resource_id 判斷綁定狀態一致。
        """
        if not urls:
            return 0

        stmt = (
            update(self.model)
            .where(
                self.model.url.in_(urls),
                self.model.resource_type == resource_type,
                self.model.resource_id == resource_id,
            )
            .values(resource_id=UNBOUND_RESOURCE_ID)  # 只重置 resource_id
        )
        result = await self.db.execute(stmt)
        await self._save_to_db()
        return cast(CursorResult, result).rowcount

    def _bound_exists_subqueries(self) -> tuple:
        """三表引用 EXISTS 子查詢（note 附件 / food / exercise 圖片）。"""
        note_bound = exists().where(NoteFileAttachment.file_resource_id == self.model.id)
        food_bound = exists().where(FoodItem.image_file_id == self.model.id)
        exercise_bound = exists().where(Exercise.image_file_id == self.model.id)
        return note_bound, food_bound, exercise_bound
