from sqlalchemy import ColumnElement, SQLColumnExpression, delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.note.models import NoteFileAttachment
from app.shared.base_repository import BaseRepository


class NoteFileAttachmentRepository(BaseRepository[NoteFileAttachment]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=NoteFileAttachment, db=db)

    async def list_by_note_id(self, note_id: int) -> list[NoteFileAttachment]:
        """取得筆記目前圖片關聯，依內容順序排序。"""
        stmt = (
            select(self.model)
            .where(self.model.note_id == note_id)
            .order_by(self.model.sort_order.asc(), self.model.id.asc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_referenced_file_ids(self, file_ids: list[int]) -> set[int]:
        """回傳被筆記附件引用的 file_resource_id 子集（批次 reference projection）。"""
        if not file_ids:
            return set()
        stmt = select(self.model.file_resource_id).where(self.model.file_resource_id.in_(file_ids))
        result = await self.db.execute(stmt)
        return set(result.scalars().all())

    async def delete_by_note_id_and_file_ids(self, note_id: int, file_ids: set[int]) -> None:
        """刪除指定筆記與檔案集合的附件關聯。"""
        if not file_ids:
            return
        await self.db.execute(
            delete(self.model).where(
                self.model.note_id == note_id,
                self.model.file_resource_id.in_(file_ids),
            )
        )

    async def save_changes(self, new_items: list[NoteFileAttachment] | None = None) -> None:
        """flush 新增與已載入附件的變更。"""
        await self._save_to_db(new_items if new_items else None)

    @staticmethod
    def file_bound_exists(file_id_column: SQLColumnExpression[int]) -> ColumnElement[bool]:
        """筆記附件是否引用該 FileResource.id 的 EXISTS 條件。"""
        return exists().where(NoteFileAttachment.file_resource_id == file_id_column)
