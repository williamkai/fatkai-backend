import asyncio
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.integrations.webpush.client import WebPushClient, WebPushOutcome, WebPushResult
from app.shared.security import TokenUser


@dataclass(frozen=True, slots=True)
class _PushTarget:
    """推播所需的訂閱欄位快照：結束 transaction 後 ORM 物件會過期，不可再讀取。"""

    id: int
    endpoint: str
    p256dh: str
    auth: str


class NotificationService:
    def __init__(
        self, session: AsyncSession, subscription_repo: PushSubscriptionRepository, webpush: WebPushClient
    ) -> None:
        self.session = session
        self.subscription_repo = subscription_repo
        self.webpush = webpush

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
        if not self.webpush.is_configured:
            raise NotificationNotConfiguredError()
        subscriptions = await self.subscription_repo.list_by_user_ids(user_ids)
        # 各裝置的推播 HTTP 呼叫互相獨立、不觸碰 DB，符合 known-design §1 的允許例外，故併發送出，
        # 避免序列疊加逾時卡住呼叫方；但失效訂閱的刪除／commit
        # 共用同一個 AsyncSession，不可併發，因此 _send_one 只回傳送出結果，DB 清理另外序列處理。
        # 先保存 id：BaseRepository.delete() 會 expire_all()，之後讀 ORM 屬性會 MissingGreenlet
        targets = [_PushTarget(s.id, s.endpoint, s.p256dh, s.auth) for s in subscriptions]
        subscription_ids = [target.id for target in targets]
        # 單次推播最長等到 WebPushClient 的逾時：先結束唯讀 transaction，網路等待期間不占用 DB connection。
        # 呼叫端不得帶著未提交的寫入進來（目前唯一呼叫者是 Chat 離線推播，只讀取）。
        await self.session.rollback()
        # semaphore 每次呼叫新建，不跨 event loop 共用；以此限制同時出站的推播請求數
        semaphore = asyncio.Semaphore(PUSH_SEND_MAX_CONCURRENCY)
        results = await asyncio.gather(*(self._send_bounded(semaphore, target, payload) for target in targets))
        has_expired = False
        for subscription_id, result in zip(subscription_ids, results, strict=True):
            if result is not None:
                has_expired |= await self._handle_send_result(subscription_id, result)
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
    ) -> WebPushResult | None:
        async with semaphore:
            return await self._send_one(subscription, payload)

    async def _send_one(self, subscription: _PushTarget, payload: PushNotificationPayload) -> WebPushResult | None:
        """純網路 I/O，不觸碰 DB；回傳送出結果供 `send_to_users` 序列處理 DB 善後，未送出時回傳 None
        （多個 `_send_one` 會被 `asyncio.gather()` 併發呼叫，DB 寫入不可在這裡發生，見 known-design §1）。"""
        # 派發前再驗一次：白名單上線前已存入的 endpoint 不能繞過 schema 驗證
        if not is_allowed_push_endpoint(subscription.endpoint):
            logger.bind(subscription_id=subscription.id).warning("推播 endpoint 不在允許的服務網域內，已跳過")
            return None
        return await self.webpush.send(
            endpoint=subscription.endpoint,
            p256dh=subscription.p256dh,
            auth=subscription.auth,
            data=payload.model_dump_json(),
        )

    async def _handle_send_result(self, subscription_id: int, result: WebPushResult) -> bool:
        """回傳是否刪除了失效訂閱；`send_to_users` 依此在迴圈外統一 commit 一次，避免 N 個失效裝置產生 N 次 commit。"""
        if result.outcome is WebPushOutcome.EXPIRED:
            await self.subscription_repo.delete(subscription_id)
            return True
        if result.outcome is not WebPushOutcome.DELIVERED:
            # 暫時性失敗只記錄後跳過，不重試：這條呼叫鏈與呼叫方（WebSocket 收訊迴圈）共用同一個 AsyncSession，
            # 重試只會放大連線被卡住的最壞時間。
            logger.bind(
                subscription_id=subscription_id, outcome=result.outcome.value, status_code=result.status_code
            ).warning("推播發送失敗，已跳過")
        return False
