from __future__ import annotations

from loguru import logger

from app.core.exceptions import EmailSendError
from app.features.auth.schemas.admin_schema import AdminTestEmailResult
from app.integrations.resend.client import ResendClient
from app.utils.date_utils import now_utc


class ResendEmailSender:
    """組裝驗證信與 Admin 測試信，未設定供應商時略過驗證信。"""

    def __init__(self, client: ResendClient) -> None:
        self.client = client

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        if not self.client.is_configured:
            logger.info("驗證信略過寄送：Resend 未設定（not configured）")
            return
        await self.client.send_email(
            recipient=to_email,
            subject="請確認你的信箱",
            html=f"""
                <p>您好，</p>
                <p>請點擊以下連結完成信箱驗證，並在開啟的頁面設定您的登入密碼：</p>
                <p><a href="{verify_link}">{verify_link}</a></p>
                <p>若非本人操作，請忽略此信。</p>
            """,
        )

    async def send_test_email(self, to_email: str) -> AdminTestEmailResult:
        """
        Admin 測試信：驗證目前寄件網域與 Resend 設定是否正常運作。

        與 send_verification_email 不同，這裡未設定 API Key / 寄件人時直接視為失敗，
        因為此功能的目的就是讓 Admin 得知設定是否正常，靜默略過會失去測試意義。
        """
        from_email = self.client.from_email
        requested_at = now_utc()

        html = f"""
                <p>這是一封測試信件，用於確認目前寄件網域與 Resend 設定是否正常運作。</p>
                <p>寄件人：{from_email}</p>
                <p>送出時間（UTC）：{requested_at.isoformat()}</p>
            """

        try:
            message_id = await self.client.send_email(recipient=to_email, subject="Fatkai 測試信件", html=html)
            # 收到 Resend 成功回應後才取時間：代表 Resend 受理時間（SDK 不回傳 provider 時間戳）
            accepted_at = now_utc()
        except EmailSendError as e:
            raise EmailSendError(message="測試信寄送失敗，請確認 Resend 設定或稍後再試") from e

        return AdminTestEmailResult(
            to_email=to_email,
            from_email=str(from_email),
            provider_message_id=message_id,
            sent_at=accepted_at,
        )
