from datetime import datetime

from pydantic import EmailStr, Field

from app.shared.base_schema import AutoSchema


class AdminTestEmailRequest(AutoSchema):
    """[Admin 測試信] 指定收件信箱，驗證目前寄件網域與 Resend 設定是否正常。"""

    to_email: EmailStr = Field(..., description="測試信收件信箱", examples=["admin@example.com"])


class AdminTestEmailResult(AutoSchema):
    """[Admin 測試信] 寄送結果，供對照 Resend Dashboard 紀錄。"""

    to_email: EmailStr = Field(..., description="收件信箱")
    from_email: EmailStr = Field(..., description="寄件信箱（依目前 RESEND 設定）")
    provider_message_id: str = Field(..., description="Resend 回傳的訊息 ID")
    sent_at: datetime = Field(..., description="Resend 受理時間（UTC）：收到 Resend 成功回應的時間，非實際投遞時間")
