from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.features.note.models import Comment
from app.features.note.repositories import CommentRepository
from app.features.note.schemas.comment_schema import CommentCreate, CommentUpdate
from app.shared.security import TokenUser


class CommentService:
    def __init__(self, session: AsyncSession, comment_repo: CommentRepository) -> None:
        self.session = session
        self.comment_repo = comment_repo

    async def list_my_comment_ids(self, note_id: int, current_user: TokenUser) -> list[int]:
        return await self.comment_repo.list_owned_comment_ids(note_id=note_id, user_id=current_user.user_id)

    async def delete_comment(self, note_id: int, comment_id: int, current_user: TokenUser) -> bool:
        comment = await self._get_owned_comment(note_id, comment_id, current_user)
        deleted = await self.comment_repo.soft_delete(comment.id)
        if not deleted:
            raise NotFoundError(message="找不到該留言")
        await self.session.commit()
        return True

    async def create_comment_uncommitted(self, note_id: int, user_id: int, obj_in: CommentCreate) -> Comment:
        """建立留言但不 commit；由呼叫端（跨 feature Use Case）於完成聚合後統一 commit。"""
        parent_comment_id = await self._validate_parent(note_id, obj_in.parent_comment_id)
        data = {
            "note_id": note_id,
            "user_id": user_id,
            "parent_comment_id": parent_comment_id,
            "is_anonymous": obj_in.is_anonymous,
            "content": obj_in.content,
        }
        return await self.comment_repo.create(data)

    async def update_comment_uncommitted(
        self, note_id: int, comment_id: int, current_user: TokenUser, obj_in: CommentUpdate
    ) -> Comment:
        """更新留言內容但不 commit；由呼叫端（跨 feature Use Case）於組裝回應後統一 commit。"""
        comment = await self._get_owned_comment(note_id, comment_id, current_user)
        return await self.comment_repo.update_instance(comment, {"content": obj_in.content})

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_owned_comment(self, note_id: int, comment_id: int, current_user: TokenUser) -> Comment:
        comment = await self.comment_repo.get_by_id(comment_id)
        if not comment or comment.note_id != note_id:
            raise NotFoundError(message="找不到該留言")
        if comment.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權操作此留言")
        return comment

    async def _validate_parent(self, note_id: int, parent_comment_id: int | None) -> int | None:
        if parent_comment_id is None:
            return None
        parent = await self.comment_repo.get_by_id(parent_comment_id)
        if not parent:
            raise NotFoundError(message="回覆對象不存在")
        if parent.note_id != note_id:
            raise BusinessError(message="回覆對象須與留言屬於同一篇筆記")
        if parent.parent_comment_id is not None:
            raise BusinessError(message="不支援巢狀回覆，請回覆至原留言")
        return parent_comment_id
