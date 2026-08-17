from app.shared.base_schema import AutoSchema


class NotificationOptionsRead(AutoSchema):
    """推播模組靜態選項"""

    vapid_public_key: str | None
