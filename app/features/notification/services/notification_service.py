import asyncio
from dataclasses import dataclass

from loguru import logger
from pywebpush import WebPushException, webpush_async
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import DatabaseError, NotificationNotConfiguredError
from app.features.notification.constants import PUSH_SEND_MAX_CONCURRENCY, PUSH_SUBSCRIPTIONS_MAX_PER_USER
from app.features.notification.models import PushSubscription
from app.features.notification.repositories import PushSubscriptionRepository
from app.features.notification.schemas.push_subscription_schema import (
    PushNotificationPayload,
    PushSubscriptionCreate,
    PushSubscriptionRead,
)
from app.features.notification.utils.push_endpoint import is_allowed_push_endpoint
from app.shared.security import TokenUser

_EXPIRED_SUBSCRIPTION_STATUS_CODES = {404, 410}
"""推播服務回這兩碼代表該 endpoint 已失效（使用者解除瀏覽器授權、清除瀏覽器資料等），
應直接刪除訂閱，而非視為暫時性錯誤重試。"""

_PUSH_TIMEOUT_SECONDS = 10
"""單次推播請求逾時秒數；逾時視同單一裝置推播失敗，記錄後直接跳過，不重試——這條呼叫鏈與
呼叫方（WebSocket 收訊迴圈）共用同一個 AsyncSession，重試只會放大連線被卡住的最壞時間。"""


@dataclass(frozen=True, slots=True)
class _PushTarget:
    """推播所需的訂閱欄位快照：結束 transaction 後 ORM 物件會過期，不可再讀取。"""

    id: int
    endpoint: str
    p256dh: str
    auth: str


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
            subscription = await self._create_or_recover(obj_in.endpoint, values)
        subscription_read = PushSubscriptionRead.model_validate(subscription)
        await self.subscription_repo.prune_oldest_beyond_limit(current_user.user_id, PUSH_SUBSCRIPTIONS_MAX_PER_USER)
        await self.session.commit()
        return subscription_read

    async def unsubscribe(self, current_user: TokenUser, endpoint: str) -> bool:
        deleted = await self.subscription_repo.delete_by_owner_and_endpoint(current_user.user_id, endpoint)
        await self.session.commit()
        return deleted

    async def send_to_users(self, user_ids: list[int], payload: PushNotificationPayload) -> None:
        """對多個使用者名下所有訂閱裝置送出推播；單一裝置失敗（含已失效）不影響其餘裝置。"""
        if not settings.VAPID.public_key or not settings.VAPID.private_key:
            raise NotificationNotConfiguredError()
        subscriptions = await self.subscription_repo.list_by_user_ids(user_ids)
        # 各裝置的推播 HTTP 呼叫互相獨立、不觸碰 DB，符合 known-design §1 的允許例外，故併發送出，
        # 避免序列疊加逾時卡住呼叫方（見 _PUSH_TIMEOUT_SECONDS 說明）；但失效訂閱的刪除／commit
        # 共用同一個 AsyncSession，不可併發，因此 _send_one 只回傳失敗例外，DB 清理另外序列處理。
        # 先保存 id：BaseRepository.delete() 會 expire_all()，之後讀 ORM 屬性會 MissingGreenlet
        targets = [_PushTarget(s.id, s.endpoint, s.p256dh, s.auth) for s in subscriptions]
        subscription_ids = [target.id for target in targets]
        # 推播最長等 _PUSH_TIMEOUT_SECONDS：先結束唯讀 transaction，網路等待期間不占用 DB connection。
        # 呼叫端不得帶著未提交的寫入進來（目前唯一呼叫者是 Chat 離線推播，只讀取）。
        await self.session.rollback()
        # semaphore 每次呼叫新建，不跨 event loop 共用；以此限制同時出站的推播請求數
        semaphore = asyncio.Semaphore(PUSH_SEND_MAX_CONCURRENCY)
        errors = await asyncio.gather(*(self._send_bounded(semaphore, target, payload) for target in targets))
        has_expired = False
        for subscription_id, error in zip(subscription_ids, errors, strict=True):
            if error is not None:
                has_expired |= await self._handle_send_failure(subscription_id, error)
        if has_expired:
            await self.session.commit()

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _create_or_recover(self, endpoint: str, values: dict[str, str | int | None]) -> PushSubscription:
        """endpoint UNIQUE 約束下的併發建立保護：兩個並發請求都讀到 existing=None 時，
        後 flush 的那個改為重查並覆寫贏得競態的那一筆，而非讓 IntegrityError 裸露成 500
        （模式比照 known-design §10／§20）。"""
        try:
            async with self.session.begin_nested():
                return await self.subscription_repo.create({"endpoint": endpoint, **values})
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raced = await self.subscription_repo.get_by_endpoint(endpoint)
                if raced is not None:
                    return await self.subscription_repo.update_instance(raced, values)
            raise

    async def _send_bounded(
        self, semaphore: asyncio.Semaphore, subscription: _PushTarget, payload: PushNotificationPayload
    ) -> WebPushException | None:
        async with semaphore:
            return await self._send_one(subscription, payload)

    async def _send_one(self, subscription: _PushTarget, payload: PushNotificationPayload) -> WebPushException | None:
        """純網路 I/O，不觸碰 DB；失敗時回傳例外供 `send_to_users` 序列處理 DB 善後
        （多個 `_send_one` 會被 `asyncio.gather()` 併發呼叫，DB 寫入不可在這裡發生，見 known-design §1）。"""
        # 派發前再驗一次：白名單上線前已存入的 endpoint 不能繞過 schema 驗證
        if not is_allowed_push_endpoint(subscription.endpoint):
            logger.bind(subscription_id=subscription.id).warning("推播 endpoint 不在允許的服務網域內，已跳過")
            return None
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
            return error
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
        return None

    async def _handle_send_failure(self, subscription_id: int, error: WebPushException) -> bool:
        """回傳是否刪除了失效訂閱；`send_to_users` 依此在迴圈外統一 commit 一次，避免 N 個失效裝置產生 N 次 commit。"""
        status_code = getattr(error.response, "status", None)
        if status_code in _EXPIRED_SUBSCRIPTION_STATUS_CODES:
            await self.subscription_repo.delete(subscription_id)
            return True
        logger.bind(subscription_id=subscription_id, status_code=status_code).warning(f"推播發送失敗: {error}")
        return False
