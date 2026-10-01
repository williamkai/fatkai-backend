from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.realtime import publish_event
from app.features.note.constants import CommentEventType, note_comments_channel
from app.features.note.models import Comment
from app.features.note.repositories import CommentRepository, NoteRepository
from app.features.note.schemas.comment_schema import CommentCreate, CommentListParams, CommentUpdate
from app.features.note.services import CommentService
from app.features.user.repositories import PublicUserIdentity, UserRepository
from app.shared.base_schema import PageData
from app.shared.security import TokenUser
from app.use_cases.note.schemas import CommentRead, CommentThreadRead


class CommentUseCase:
    """留言讀寫聚合：Note 可留言性檢查（僅限公開筆記）+ Comment 讀寫 + User 公開識別資訊 projection。"""

    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        note_repo: NoteRepository,
        comment_repo: CommentRepository,
        comment_service: CommentService,
        user_repo: UserRepository,
        redis: Redis,
    ) -> None:
        self.session = session
        self.note_repo = note_repo
        self.comment_repo = comment_repo
        self.comment_service = comment_service
        self.user_repo = user_repo
        self.redis = redis

    async def create_comment(self, note_id: int, current_user: TokenUser, obj_in: CommentCreate) -> CommentRead:
        # 這支方法是 REST POST /notes/{note_id}/comments 的實作，跟 WebSocket 完全無關的一般
        # HTTP request-response；只有最後一行 self._publish(...) 才是跟 WS 接上的地方——
        # 資料庫寫入、commit、組好回傳給發文者自己的 CommentRead 之後，「順便」推播給所有
        # 正連著這篇筆記 WS 的前端（包含發文者自己那條連線也會收到，前端靠比對 id 避免重複插入）。
        await self._ensure_commentable_note(note_id)
        comment = await self.comment_service.create_comment_uncommitted(
            note_id=note_id,
            user_id=current_user.user_id,
            obj_in=obj_in,
        )
        # 回應在 commit 前組好：commit 後才查 identity 若失敗會回 500，但留言已寫入，
        # 呼叫端重送 POST 會建立重複留言（L-053）；推播仍維持 commit 後盡力發布。
        identity = await self._resolve_identity(comment)
        comment_read = self._to_read(comment, identity)
        await self.session.commit()
        await self._publish(note_id, CommentEventType.CREATED, comment_read)
        return comment_read

    async def update_comment(
        self, note_id: int, comment_id: int, current_user: TokenUser, obj_in: CommentUpdate
    ) -> CommentRead:
        # 跟 create_comment 同一套模式：REST PATCH 完成寫入後，最後一行 _publish() 才是接上 WS 的地方。
        # 父 Note 必須仍為公開：Note 轉私人／下架／刪除後，既有 WS 連線可能還沒斷，
        # 不擋的話修改後的內容會推播給原本的匿名訪客（H-001）。
        await self._ensure_commentable_note(note_id)
        comment = await self.comment_service.update_comment_uncommitted(
            note_id=note_id,
            comment_id=comment_id,
            current_user=current_user,
            obj_in=obj_in,
        )
        identity = await self._resolve_identity(comment)
        comment_read = self._to_read(comment, identity)
        await self.session.commit()
        await self._publish(note_id, CommentEventType.UPDATED, comment_read)
        return comment_read

    async def ensure_commentable_note(self, note_id: int) -> None:
        """供留言 WebSocket endpoint 在 accept 連線前驗證 note_id 為公開筆記；找不到則拋 NotFoundError。
        這是 WS endpoint（note_comment_ws.py 的 Step 3）唯一直接呼叫這個 Use Case 的地方；
        WS 本身完全不觸碰留言的讀寫，讀寫都是走各自獨立的 REST endpoint。"""
        await self._ensure_commentable_note(note_id)

    async def release_transaction(self) -> None:
        """結束目前的唯讀 transaction，把 DB connection 還給 pool。

        留言 WS 與 request 共用同一個 Session；通過可留言性檢查、進入等待迴圈前必須呼叫，
        否則 SQLAlchemy autobegin 的 transaction 會佔用 connection 直到連線結束，
        免登入的長連線可耗盡連線池（C1，比照聊天室 M-012）。
        呼叫時沒有未提交的寫入，這裡只丟棄唯讀 transaction。
        """
        await self.session.rollback()

    async def list_comments(self, note_id: int, params: CommentListParams) -> PageData[CommentThreadRead]:
        await self._ensure_commentable_note(note_id)
        page_data = await self.comment_repo.list_top_level_by_note(note_id, page=params.page, per_page=params.per_page)
        top_level = list(page_data.items)
        replies = list(await self.comment_repo.list_replies_by_parent_ids([c.id for c in top_level]))

        visible_user_ids = [c.user_id for c in (*top_level, *replies) if not c.is_anonymous]
        identities = await self.user_repo.map_public_identity_by_user_ids(visible_user_ids)

        replies_by_parent: dict[int, list[Comment]] = {}
        for reply in replies:
            if reply.parent_comment_id is None:
                continue
            replies_by_parent.setdefault(reply.parent_comment_id, []).append(reply)

        items = [
            CommentThreadRead(
                comment=self._to_read(comment, None if comment.is_anonymous else identities.get(comment.user_id)),
                replies=[
                    self._to_read(reply, None if reply.is_anonymous else identities.get(reply.user_id))
                    for reply in replies_by_parent.get(comment.id, [])
                ],
            )
            for comment in top_level
        ]
        return PageData.from_pagination(page_data, items)

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _publish(self, note_id: int, event: CommentEventType, comment_read: CommentRead) -> None:
        """create_comment／update_comment 共用的推播出口；note_comments_channel(note_id) 算出的
        頻道字串要跟 note_comment_ws.py 用同一個函式算出的 room key 一致，兩邊才能對上。"""
        await publish_event(self.redis, note_comments_channel(note_id), event.value, comment_read)

    async def _ensure_commentable_note(self, note_id: int) -> None:
        """留言僅開放於 visibility=public 的筆記；私人筆記無其他使用者可見，故不開放留言。"""
        note = await self.note_repo.get_public_by_id(note_id)
        if not note:
            raise NotFoundError(message="找不到該筆記，或該筆記尚未公開")

    async def _resolve_identity(self, comment: Comment) -> PublicUserIdentity | None:
        if comment.is_anonymous:
            return None
        identities = await self.user_repo.map_public_identity_by_user_ids([comment.user_id])
        return identities.get(comment.user_id)

    @staticmethod
    def _to_read(comment: Comment, identity: PublicUserIdentity | None) -> CommentRead:
        is_deleted = comment.deleted_at is not None
        return CommentRead(
            id=comment.id,
            note_id=comment.note_id,
            parent_comment_id=comment.parent_comment_id,
            is_anonymous=comment.is_anonymous,
            is_deleted=is_deleted,
            author_uuid=identity.user_uuid if identity else None,
            author_nickname=identity.nickname if identity else None,
            content=None if is_deleted else comment.content,
            created_at=comment.created_at,
            updated_at=comment.updated_at,
        )
