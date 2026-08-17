from app.features.chat.repositories import ChatRoomMemberRepository
from app.features.chat.services import ChatRoomService
from app.features.notification.schemas.push_subscription_schema import PushNotificationPayload
from app.features.notification.services import NotificationService

_PUSH_BODY_MAX_LENGTH = 80
_PUSH_TITLE = "聊天室新訊息"


class NotifyOfflineMembersUseCase:
    """聊天室有新訊息時，對「是房間成員、未被封鎖、非發送者本人、且目前未連線該房間 WS」的
    使用者送 Web Push；已連線的成員已經即時收到 WS 廣播，不重複推播。純讀取＋派送，
    不寫聊天室資料，NotificationService 內部自行管理推播失敗／訂閱過期的 commit。"""

    def __init__(
        self,
        member_repo: ChatRoomMemberRepository,
        room_service: ChatRoomService,
        notification_service: NotificationService,
    ) -> None:
        self.member_repo = member_repo
        self.room_service = room_service
        self.notification_service = notification_service

    async def execute(self, room_id: int, sender_user_id: int, sender_display_name: str, content: str) -> None:
        members = await self.member_repo.list_by_room(room_id)
        online_user_ids = set(await self.room_service.get_online_user_ids(room_id))
        target_user_ids = [
            member.user_id
            for member in members
            if member.banned_at is None and member.user_id != sender_user_id and member.user_id not in online_user_ids
        ]
        if not target_user_ids:
            return

        body = content if len(content) <= _PUSH_BODY_MAX_LENGTH else content[:_PUSH_BODY_MAX_LENGTH] + "…"
        payload = PushNotificationPayload(
            title=_PUSH_TITLE,
            body=f"{sender_display_name}：{body}",
            # 前端聊天室路由是 /chat/:roomId（見 vue-frontend routes.ts），不是後端 API 路徑
            # /v1/chat/rooms/{id}，兩者刻意不同，這裡要對到前端路由。
            url=f"/chat/{room_id}",
        )
        await self.notification_service.send_to_users(target_user_ids, payload)
