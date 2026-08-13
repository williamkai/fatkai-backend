from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.core.realtime import publish_event
from app.features.chat.constants import ChatEventType, chat_room_channel
from app.features.chat.models import ChatRoomMember
from app.features.chat.repositories import ChatMessageRepository, ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.schemas.chat_message_schema import ChatMessageCreate, ChatMessageListParams, ChatMessageRead
from app.shared.security import TokenUser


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

    async def send_message(
        self, current_user: TokenUser, room_id: int, obj_in: ChatMessageCreate
    ) -> ChatMessageRead:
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
        )
        await publish_event(
            self.redis, chat_room_channel(room_id), ChatEventType.MESSAGE_CREATED.value, message_read
        )
        return message_read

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
