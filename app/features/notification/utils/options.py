"""推播靜態選項組裝（無 DB）。"""

from app.core.config import settings
from app.features.notification.schemas.options_schema import NotificationOptionsRead


def build_notification_options() -> NotificationOptionsRead:
    """回傳前端訂閱推播時要帶入 `applicationServerKey` 的 VAPID 公鑰；未設定時為 None，
    前端應視為推播功能尚未啟用。"""
    return NotificationOptionsRead(vapid_public_key=settings.VAPID.public_key)
