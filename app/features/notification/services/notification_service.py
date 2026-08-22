from loguru import logger
from pywebpush import WebPushException, webpush_async
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotificationNotConfiguredError
from app.features.notification.models import PushSubscription
from app.features.notification.repositories import PushSubscriptionRepository
from app.features.notification.schemas.push_subscription_schema import (
    PushNotificationPayload,
    PushSubscriptionCreate,
    PushSubscriptionRead,
)
from app.shared.security import TokenUser

_EXPIRED_SUBSCRIPTION_STATUS_CODES = {404, 410}
"""推播服務回這兩碼代表該 endpoint 已失效（使用者解除瀏覽器授權、清除瀏覽器資料等），
應直接刪除訂閱，而非視為暫時性錯誤重試。"""

_PUSH_TIMEOUT_SECONDS = 10
"""單次推播請求逾時秒數；逾時視同單一裝置推播失敗，記錄後直接跳過，不重試——這條呼叫鏈與
呼叫方（WebSocket 收訊迴圈）共用同一個 AsyncSession，重試只會放大連線被卡住的最壞時間。"""


class NotificationService:
    def __init__(self, session: AsyncSession, subscription_repo: PushSubscriptionRepository) -> None:
        self.session = session
        self.subscription_repo = subscription_repo

    async def subscribe(self, current_user: TokenUser, obj_in: PushSubscriptionCreate) -> PushSubscriptionRead:
        """endpoint 全站唯一：同一裝置重新訂閱（金鑰輪替）或換帳號登入都直接覆寫既有 row 的
        歸屬與金鑰，不保留歷史，避免同一實體裝置在資料庫留下多筆失效訂閱。"""
        existing = await self.subscription_repo.get_by_endpoint(obj_in.endpoint)
        values = {
            "user_id": current_user.user_id,
            "p256dh": obj_in.p256dh,
            "auth": obj_in.auth,
            "user_agent": obj_in.user_agent,
        }
        if existing is not None:
            subscription = await self.subscription_repo.update_instance(existing, values)
        else:
            subscription = await self.subscription_repo.create({"endpoint": obj_in.endpoint, **values})
        await self.session.commit()
        return PushSubscriptionRead.model_validate(subscription)

    async def unsubscribe(self, current_user: TokenUser, endpoint: str) -> bool:
        deleted = await self.subscription_repo.delete_by_owner_and_endpoint(current_user.user_id, endpoint)
        await self.session.commit()
        return deleted

    async def send_to_users(self, user_ids: list[int], payload: PushNotificationPayload) -> None:
        """對多個使用者名下所有訂閱裝置送出推播；單一裝置失敗（含已失效）不影響其餘裝置。"""
        if not settings.VAPID.public_key or not settings.VAPID.private_key:
            raise NotificationNotConfiguredError()
        subscriptions = await self.subscription_repo.list_by_user_ids(user_ids)
        for subscription in subscriptions:
            await self._send_one(subscription, payload)

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _send_one(self, subscription: PushSubscription, payload: PushNotificationPayload) -> None:
        try:
            await webpush_async(
                subscription_info={
                    "endpoint": subscription.endpoint,
                    "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                },
                data=payload.model_dump_json(),
                vapid_private_key=settings.VAPID.private_key,
                vapid_claims={"sub": settings.VAPID.subject},
                timeout=_PUSH_TIMEOUT_SECONDS,
            )
        except WebPushException as error:
            await self._handle_send_failure(subscription, error)
        except TimeoutError:
            logger.bind(subscription_id=subscription.id, timeout_seconds=_PUSH_TIMEOUT_SECONDS).warning(
                "推播發送逾時，已跳過"
            )
        except Exception as error:
            # pywebpush 底層網路層例外（如連線被拒絕、DNS 失敗）不是 WebPushException 的子類，
            # 但同樣屬於「這一台裝置」的暫時性失敗，不應中斷同一批次其餘裝置的推播。
            logger.bind(subscription_id=subscription.id, exception_type=type(error).__name__).warning(
                "推播發送因網路層例外失敗，已跳過"
            )

    async def _handle_send_failure(self, subscription: PushSubscription, error: WebPushException) -> None:
        status_code = getattr(error.response, "status", None)
        if status_code in _EXPIRED_SUBSCRIPTION_STATUS_CODES:
            await self.subscription_repo.delete(subscription.id)
            await self.session.commit()
            return
        logger.bind(subscription_id=subscription.id, status_code=status_code).warning(f"推播發送失敗: {error}")
