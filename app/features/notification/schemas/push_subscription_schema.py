from datetime import datetime

from pydantic import Field, field_validator

from app.features.notification.constants import (
    PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH,
    PUSH_SUBSCRIPTION_KEY_MAX_LENGTH,
    PUSH_SUBSCRIPTION_USER_AGENT_MAX_LENGTH,
)
from app.features.notification.utils.push_endpoint import is_allowed_push_endpoint
from app.shared.base_schema import AutoSchema


class PushSubscriptionCreate(AutoSchema):
    """[建立請求] 瀏覽器 `PushManager.subscribe()` 回傳的訂閱資訊，原樣轉送給後端保存"""

    endpoint: str = Field(
        ..., min_length=1, max_length=PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH, description="推播服務端點網址"
    )
    p256dh: str = Field(
        ..., min_length=1, max_length=PUSH_SUBSCRIPTION_KEY_MAX_LENGTH, description="訂閱公鑰 (P-256 ECDH)"
    )
    auth: str = Field(..., min_length=1, max_length=PUSH_SUBSCRIPTION_KEY_MAX_LENGTH, description="訂閱驗證密鑰")
    user_agent: str | None = Field(
        None, max_length=PUSH_SUBSCRIPTION_USER_AGENT_MAX_LENGTH, description="訂閱來源瀏覽器 User-Agent"
    )

    @field_validator("endpoint")
    @classmethod
    def validate_push_service_endpoint(cls, value: str) -> str:
        if not is_allowed_push_endpoint(value):
            raise ValueError("endpoint 必須是瀏覽器 Web Push 服務的 https 網址")
        return value


class PushSubscriptionDelete(AutoSchema):
    """[取消訂閱請求] 以 endpoint 指定要移除的訂閱；放在 body 而非 URL，避免寫入 access log（L-065）"""

    endpoint: str = Field(
        ..., min_length=1, max_length=PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH, description="推播服務端點網址"
    )


class PushSubscriptionRead(AutoSchema):
    """[回應] 單筆訂閱紀錄"""

    id: int = Field(..., description="訂閱 ID")
    endpoint: str = Field(..., description="推播服務端點網址")
    user_agent: str | None = Field(None, description="訂閱來源瀏覽器 User-Agent")
    created_at: datetime = Field(..., description="建立時間")


class PushNotificationPayload(AutoSchema):
    """[推播內容] 送給瀏覽器 Service Worker `push` 事件的 JSON payload"""

    title: str = Field(..., min_length=1, max_length=100, description="通知標題")
    body: str = Field(..., min_length=1, max_length=500, description="通知內容")
    url: str | None = Field(None, max_length=500, description="點擊通知後要開啟的網址（相對或絕對路徑）")
