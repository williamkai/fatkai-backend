from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.core.realtime import publish_event
from app.features.note.constants import COMMENT_REPLIES_MAX_PER_THREAD, CommentEventType, note_comments_channel
from app.features.note.models import Comment
from app.features.note.repositories import CommentRepository, NoteRepository
from app.features.note.schemas.comment_schema import CommentCreate, CommentPatch, CommentUpdate
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


class CommentService:
    def __init__(
        self, session: AsyncSession, comment_repo: CommentRepository, note_repo: NoteRepository, redis: Redis
    ) -> None:
        self.session = session
        self.comment_repo = comment_repo
        self.note_repo = note_repo
        self.redis = redis

    async def list_my_comment_ids(self, note_id: int, current_user: TokenUser) -> list[int]:
        """Note 不存在、非公開或已刪除時依文件回空陣列，不回傳既有留言 ID（L-052）。"""
        if not await self.note_repo.get_public_by_id(note_id):
            return []
        return await self.comment_repo.list_owned_comment_ids(note_id=note_id, user_id=current_user.user_id)

    async def delete_comment(self, note_id: int, comment_id: int, current_user: TokenUser) -> bool:
        comment = await self._get_comment_or_raise(note_id, comment_id)
        if comment.user_id != current_user.user_id and not await self._is_note_privileged(note_id, current_user):
            raise AccessDeniedError(message="無權操作此留言")
        deleted = await self.comment_repo.soft_delete(comment.id)
        if not deleted:
            raise NotFoundError(message="找不到該留言")
        await self.session.commit()
        # comment 物件在 soft_delete() 內的 expire_all() 後已標記過期，
        # 直接讀取屬性會在 async session 下觸發隱式 lazy-load 而丟 MissingGreenlet，
        # 故只用既有的純量參數與 now_utc()，不去碰 ORM 物件。
        patch = CommentPatch(
            id=comment_id,
            note_id=note_id,
            content=None,
            is_deleted=True,
            updated_at=now_utc(),
        )
        # 這裡是「留言跟 WS 有關」的其中一個起點：REST DELETE 這支 API 完成資料庫刪除、
        # commit 之後，「順便」把這個變化發布到 Redis，讓所有正開著 WS 的前端即時收到通知；
        # 這支 endpoint 本身完全不是 WebSocket，發布完就結束，不等任何人回應。
        # 完整路徑：這裡 publish_event() -> Redis -> RealtimeSubscriber（每個 worker）->
        # ConnectionManager.broadcast_local() -> 前端 useNoteComments.ts 的 socket.onmessage。
        await publish_event(self.redis, note_comments_channel(note_id), CommentEventType.DELETED.value, patch)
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
    async def _get_comment_or_raise(self, note_id: int, comment_id: int) -> Comment:
        comment = await self.comment_repo.get_by_id(comment_id)
        if not comment or comment.note_id != note_id:
            raise NotFoundError(message="找不到該留言")
        return comment

    async def _get_owned_comment(self, note_id: int, comment_id: int, current_user: TokenUser) -> Comment:
        """編輯用：僅本人可編輯，筆記作者／admin 不可代編（跟 delete_comment 的代刪權限不同）。"""
        comment = await self._get_comment_or_raise(note_id, comment_id)
        if comment.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權操作此留言")
        return comment

    async def _is_note_privileged(self, note_id: int, current_user: TokenUser) -> bool:
        """筆記作者／admin 可代刪他人留言（比照 chat 房主／admin 代刪訊息的設計）。"""
        if current_user.is_admin:
            return True
        note = await self.note_repo.get_by_id(note_id)
        return note is not None and note.user_id == current_user.user_id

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
        if await self.comment_repo.count_replies(parent_comment_id) >= COMMENT_REPLIES_MAX_PER_THREAD:
            raise BusinessError(message=f"此留言的回覆已達上限（{COMMENT_REPLIES_MAX_PER_THREAD} 則）")
        return parent_comment_id
