"""以同步 Resend SDK 寄送單封郵件。"""

import asyncio

import resend

from app.core.config import settings
from app.core.exceptions import EmailSendError
from app.integrations._http import call_external

_RESEND_TIMEOUT_SECONDS = 10


class ResendClient:
    """管理供應商設定、傳輸與錯誤轉譯，不決定信件用途。"""

    @property
    def is_configured(self) -> bool:
        return bool(settings.RESEND.api_key and settings.RESEND.from_email)

    @property
    def from_email(self) -> str:
        if not self.is_configured:
            raise EmailSendError(message="Resend 尚未設定 API Key 或寄件人信箱，請確認環境變數")
        return str(settings.RESEND.from_email)

    async def send_email(self, *, recipient: str, subject: str, html: str) -> str:
        params: resend.Emails.SendParams = {
            "from": self.from_email,
            "to": recipient,
            "subject": subject,
            "html": html,
        }
        # SDK 使用全域金鑰，沿用每次寄送前設定的既有行為。
        resend.api_key = settings.RESEND.api_key
        return await call_external(
            "resend",
            "send_email",
            lambda: self._send(params),
            timeout=_RESEND_TIMEOUT_SECONDS,
            unavailable=EmailSendError,
        )

    @staticmethod
    async def _send(params: resend.Emails.SendParams) -> str:
        try:
            result = await asyncio.to_thread(resend.Emails.send, params)
        except Exception as error:
            raise EmailSendError() from error
        return result.get("id", "") if isinstance(result, dict) else ""
