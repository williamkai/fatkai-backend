from collections.abc import Sequence

from sqlalchemy import asc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.note.models import Comment
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class CommentRepository(BaseRepository[Comment]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Comment, db=db)

    async def list_top_level_by_note(
        self,
        note_id: int,
        page: int = 1,
        per_page: int = 20,
    ) -> PaginationResult[Comment]:
        """分頁查詢某筆記下的頂層留言，依建立時間由舊到新排序。
        故意不過濾軟刪除：已刪除的頂層留言仍保留原本的串位置（Use Case 會將 content 訊息隱藏），
        避免其下回覆因頂層留言消失而變成孤兒、從列表中一併不見。"""
        stmt = (
            select(Comment)
            .where(Comment.note_id == note_id, Comment.parent_comment_id.is_(None))
            .order_by(asc(Comment.created_at))
        )
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def list_replies_by_parent_ids(self, parent_ids: list[int]) -> Sequence[Comment]:
        """一次查詢多個頂層留言底下的所有回覆，避免逐筆查詢。
        同樣故意不過濾軟刪除，理由同 list_top_level_by_note。"""
        if not parent_ids:
            return []
        stmt = select(Comment).where(Comment.parent_comment_id.in_(parent_ids)).order_by(asc(Comment.created_at))
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def count_replies(self, parent_comment_id: int) -> int:
        """某頂層留言底下的回覆數；含已刪除，與公開列表實際載入的筆數一致。"""
        stmt = select(func.count(Comment.id)).where(Comment.parent_comment_id == parent_comment_id)
        return int(await self.db.scalar(stmt) or 0)

    async def list_owned_comment_ids(self, note_id: int, user_id: int) -> list[int]:
        """查詢某筆記下屬於指定使用者的留言 id（不分頂層／回覆、不分是否匿名），已刪除排除；
        供前端判斷編輯／刪除按鈕用。"""
        stmt = select(Comment.id).where(Comment.note_id == note_id, Comment.user_id == user_id)
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
