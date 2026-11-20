"""以 pywebpush 對單一瀏覽器訂閱送出一則 Web Push。"""

from dataclasses import dataclass
from enum import StrEnum

from pywebpush import WebPushException, webpush_async

from app.core.config import settings
from app.core.exceptions import NotificationNotConfiguredError, ServiceUnavailableError
from app.integrations._http import call_external

_PUSH_TIMEOUT_SECONDS = 10
"""單次推播請求逾時秒數；逾時只算這一個訂閱送出失敗，不重試。"""

_EXPIRED_STATUS_CODES = frozenset({404, 410})
"""推播服務回這兩碼代表該 endpoint 已失效（使用者解除瀏覽器授權、清除瀏覽器資料等）。"""


class WebPushOutcome(StrEnum):
    DELIVERED = "delivered"
    EXPIRED = "expired"
    """推播服務表示訂閱已失效，之後再送也不會成功。"""
    REJECTED = "rejected"
    """推播服務有回應，但不是成功也不是訂閱失效（例如 429、5xx）。"""
    FAILED = "failed"
    """沒有取得推播服務的回應：逾時、無法連線，或訂閱金鑰無法用來加密。"""


@dataclass(frozen=True, slots=True)
class WebPushResult:
    outcome: WebPushOutcome
    status_code: int | None = None


class WebPushClient:
    """管理 VAPID 金鑰、傳輸與結果分類，不決定通知對象，也不處置失效的訂閱。"""

    @property
    def is_configured(self) -> bool:
        return bool(settings.VAPID.public_key and settings.VAPID.private_key)

    async def send(self, *, endpoint: str, p256dh: str, auth: str, data: str) -> WebPushResult:
        """單一訂閱的失敗以結果回傳而不拋出：呼叫端會併發送給多個訂閱，一個失敗不應中斷其餘。"""
        if not self.is_configured:
            raise NotificationNotConfiguredError()
        try:
            await call_external(
                "webpush",
                "send",
                lambda: webpush_async(
                    subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                    data=data,
                    vapid_private_key=settings.VAPID.private_key,
                    vapid_claims={"sub": settings.VAPID.subject},
                    timeout=_PUSH_TIMEOUT_SECONDS,
                ),
                timeout=_PUSH_TIMEOUT_SECONDS,
                unavailable=ServiceUnavailableError,
            )
        except WebPushException as error:
            status_code = getattr(error.response, "status", None)
            outcome = WebPushOutcome.EXPIRED if status_code in _EXPIRED_STATUS_CODES else WebPushOutcome.REJECTED
            return WebPushResult(outcome, status_code)
        except Exception:
            # 逾時與連線失敗已由 call_external 記錄；pywebpush 的加密或底層例外不是 WebPushException 的子類，
            # 同樣只影響這一個訂閱。
            return WebPushResult(WebPushOutcome.FAILED)
        return WebPushResult(WebPushOutcome.DELIVERED)
