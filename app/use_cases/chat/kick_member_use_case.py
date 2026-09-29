from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.realtime import publish_event, publish_force_disconnect
from app.features.chat.constants import CHAT_WS_CLOSE_BANNED, ChatEventType, chat_room_channel
from app.features.chat.schemas.chat_room_member_schema import ChatRoomMemberListChanged
from app.features.chat.services import ChatRoomService
from app.features.user.repositories import UserRepository
from app.shared.security import TokenUser


class KickMemberUseCase:
    """聊天室踢人：需要跨 feature 查詢目標使用者是否為 admin（不可移除管理員），
    ChatRoomService 不得直接查詢 user feature，故由此 Use Case 協調。"""

    def __init__(
        self,
        session: AsyncSession,
        room_service: ChatRoomService,
        user_repo: UserRepository,
        redis: Redis,
    ) -> None:
        self.session = session
        self.room_service = room_service
        self.user_repo = user_repo
        self.redis = redis

    async def execute(self, current_user: TokenUser, room_id: int, target_user_id: int) -> None:
        target_is_admin = await self.user_repo.is_admin_by_id(target_user_id)
        await self.room_service._kick_member_uncommitted(
            current_user, room_id, target_user_id, target_is_admin=target_is_admin
        )
        await self.session.commit()
        channel = chat_room_channel(room_id)
        await publish_force_disconnect(self.redis, channel, user_id=target_user_id, code=CHAT_WS_CLOSE_BANNED)
        await publish_event(self.redis, channel, ChatEventType.MEMBER_LIST_CHANGED.value, ChatRoomMemberListChanged())
