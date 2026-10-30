from datetime import timedelta

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.core.realtime import publish_event
from app.features.chat.constants import CHAT_MESSAGE_EDIT_WINDOW_MINUTES, ChatEventType, chat_room_channel
from app.features.chat.models import ChatMessage, ChatRoom, ChatRoomMember
from app.features.chat.repositories import ChatMessageRepository, ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.schemas.chat_message_schema import (
    ChatMessageCreate,
    ChatMessageListParams,
    ChatMessagePatch,
    ChatMessageRead,
    ChatMessageUpdate,
)
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


class ChatMessageService:
    def __init__(
        self,
        session: AsyncSession,
        message_repo: ChatMessageRepository,
        member_repo: ChatRoomMemberRepository,
        room_repo: ChatRoomRepository,
        redis: Redis,
    ) -> None:
        self.session = session
        self.message_repo = message_repo
        self.member_repo = member_repo
        self.room_repo = room_repo
        self.redis = redis

    async def send_message(self, current_user: TokenUser, room_id: int, obj_in: ChatMessageCreate) -> ChatMessageRead:
        """跟 note 留言的 create 流程關鍵不同：這支方法沒有對應的 REST POST endpoint
        （chat_message.py 只有 GET/PATCH/DELETE），唯一呼叫入口是 chat_room_ws.py 的
        _handle_incoming_message()——也就是說，聊天訊息的「建立」本身就是走 WebSocket，
        不像 note 留言建立是走 REST、WS 只負責推播。寫入完成後一樣呼叫 publish_event()
        推播訊息本體給房間內所有連線（包含自己），沿用同一條 Redis Pub/Sub 路徑。"""
        member = await self._get_active_member_or_raise(room_id, current_user.user_id)
        if member.display_name is None:
            raise BusinessError(message="請先設定暱稱才能發言")

        message = await self.message_repo.create(
            {"room_id": room_id, "user_id": current_user.user_id, "content": obj_in.content}
        )
        await self.session.commit()

        message_read = ChatMessageRead(
            id=message.id,
            room_id=room_id,
            user_id=current_user.user_id,
            display_name=member.display_name,
            is_deleted=False,
            content=message.content,
            created_at=message.created_at,
            updated_at=message.updated_at,
        )
        await publish_event(self.redis, chat_room_channel(room_id), ChatEventType.MESSAGE_CREATED.value, message_read)
        return message_read

    async def update_message(
        self, current_user: TokenUser, room_id: int, message_id: int, obj_in: ChatMessageUpdate
    ) -> ChatMessageRead:
        # 先驗成員資格再查訊息，非成員對存在／不存在的訊息得到相同的 403，避免枚舉訊息 id。
        # 被房主／admin 封鎖的成員連不上 WS，但 REST 端點本身不經過 authorize_and_join，
        # 這裡必須另外擋，否則封鎖後仍能編輯舊訊息並即時廣播給全房間，形同封鎖失效。
        member = await self._get_active_member_or_raise(room_id, current_user.user_id)
        message = await self._get_message_or_raise(room_id, message_id)
        if message.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權編輯此訊息")
        if now_utc() - message.created_at > timedelta(minutes=CHAT_MESSAGE_EDIT_WINDOW_MINUTES):
            raise BusinessError(message=f"僅能在發送後 {CHAT_MESSAGE_EDIT_WINDOW_MINUTES} 分鐘內編輯訊息")

        updated = await self.message_repo.update_instance(message, {"content": obj_in.content})
        await self.session.commit()

        message_read = ChatMessageRead(
            id=updated.id,
            room_id=room_id,
            user_id=current_user.user_id,
            display_name=member.display_name,
            is_deleted=False,
            content=updated.content,
            created_at=updated.created_at,
            updated_at=updated.updated_at,
        )
        await publish_event(self.redis, chat_room_channel(room_id), ChatEventType.MESSAGE_UPDATED.value, message_read)
        return message_read

    async def delete_message(self, current_user: TokenUser, room_id: int, message_id: int) -> bool:
        room = await self._get_room_or_raise(room_id)
        is_privileged = current_user.is_admin or current_user.user_id == room.owner_id
        if not is_privileged:
            # 先驗成員資格再查訊息（非成員不可藉 403／404 差異枚舉訊息 id）；
            # 本人刪除自己的訊息仍須是未被封鎖的有效成員，房主／admin 代刪則不受此限。
            await self._get_active_member_or_raise(room_id, current_user.user_id)
        message = await self._get_message_or_raise(room_id, message_id)
        if message.user_id != current_user.user_id and not is_privileged:
            raise AccessDeniedError(message="無權刪除此訊息")

        deleted = await self.message_repo.soft_delete(message_id)
        if not deleted:
            raise NotFoundError(message="找不到該訊息")
        await self.session.commit()

        # message 物件在 soft_delete() 內的 expire_all() 後已標記過期，直接讀取屬性會在 async
        # session 下觸發隱式 lazy-load 而丟 MissingGreenlet，故只用既有的純量參數與 now_utc()。
        patch = ChatMessagePatch(id=message_id, room_id=room_id, content=None, is_deleted=True, updated_at=now_utc())
        await publish_event(self.redis, chat_room_channel(room_id), ChatEventType.MESSAGE_DELETED.value, patch)
        return True

    async def list_messages(
        self, current_user: TokenUser, room_id: int, params: ChatMessageListParams
    ) -> list[ChatMessageRead]:
        await self._get_active_member_or_raise(room_id, current_user.user_id)
        messages = await self.message_repo.list_before(room_id, params.before_id, params.limit)
        display_names = await self.member_repo.map_display_names_by_user_ids(
            room_id, [message.user_id for message in messages]
        )
        return [
            ChatMessageRead(
                id=message.id,
                room_id=message.room_id,
                user_id=message.user_id,
                display_name=display_names.get(message.user_id),
                is_deleted=message.deleted_at is not None,
                content=None if message.deleted_at is not None else message.content,
                created_at=message.created_at,
                updated_at=message.updated_at,
            )
            for message in messages
        ]

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_active_member_or_raise(self, room_id: int, user_id: int) -> ChatRoomMember:
        room = await self.room_repo.get_by_id(room_id)
        if room is None:
            raise NotFoundError(message="找不到該聊天室")
        member = await self.member_repo.get_by_room_and_user(room_id, user_id)
        if member is None or member.banned_at is not None:
            raise AccessDeniedError(message="您尚未加入此聊天室")
        return member

    async def _get_room_or_raise(self, room_id: int) -> ChatRoom:
        room = await self.room_repo.get_by_id(room_id)
        if room is None:
            raise NotFoundError(message="找不到該聊天室")
        return room

    async def _get_message_or_raise(self, room_id: int, message_id: int) -> ChatMessage:
        message = await self.message_repo.get_by_id(message_id)
        if message is None or message.room_id != room_id:
            raise NotFoundError(message="找不到該訊息")
        return message
