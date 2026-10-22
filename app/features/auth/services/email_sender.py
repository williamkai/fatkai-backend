from __future__ import annotations

import asyncio
from typing import Any, cast

import resend
from loguru import logger

from app.core.config import settings
from app.core.exceptions import EmailSendError
from app.features.auth.schemas.admin_schema import AdminTestEmailResult
from app.utils.date_utils import now_utc

_RESEND_TIMEOUT_SECONDS = 10
"""Resend 呼叫的整體上限；SDK 預設 30 秒會讓同步等待寄信的請求（註冊）掛太久。"""


class ResendEmailSender:
    """
    用 Resend 寄信（預設行為：未設定 API Key 則只 log，不拋錯）。
    """

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        api_key = settings.RESEND.api_key
        from_email = settings.RESEND.from_email

        if not api_key or not from_email:
            logger.info(
                "Verification email skipped: Resend provider not configured "
                "(api_key_set={api_key_set}, from_email_set={from_email_set})",
                api_key_set=bool(api_key),
                from_email_set=bool(from_email),
            )
            return

        # 設定官方 SDK 的 API Key
        resend.api_key = api_key

        params = {
            "from": str(from_email),
            "to": to_email,
            "subject": "請確認你的信箱",
            "html": f"""
                <p>您好，</p>
                <p>請點擊以下連結完成信箱驗證，並在開啟的頁面設定您的登入密碼：</p>
                <p><a href="{verify_link}">{verify_link}</a></p>
                <p>若非本人操作，請忽略此信。</p>
            """,
        }

        try:
            # 因為 resend 是同步函式，我們用 to_thread 跑在背景，避免卡住 FastAPI
            await self._send_with_timeout(params)
            logger.info("Resend send_email success")
        except Exception as e:
            logger.warning("Resend send_email failed: {err}", err=str(e))
            raise EmailSendError() from e

    async def send_test_email(self, to_email: str) -> AdminTestEmailResult:
        """
        Admin 測試信：驗證目前寄件網域與 Resend 設定是否正常運作。

        與 send_verification_email 不同，這裡未設定 API Key / 寄件人時直接視為失敗，
        因為此功能的目的就是讓 Admin 得知設定是否正常，靜默略過會失去測試意義。
        """
        api_key = settings.RESEND.api_key
        from_email = settings.RESEND.from_email

        if not api_key or not from_email:
            raise EmailSendError(message="Resend 尚未設定 API Key 或寄件人信箱，請確認環境變數")

        resend.api_key = api_key
        requested_at = now_utc()

        params = {
            "from": str(from_email),
            "to": to_email,
            "subject": "Fatkai 測試信件",
            "html": f"""
                <p>這是一封測試信件，用於確認目前寄件網域與 Resend 設定是否正常運作。</p>
                <p>寄件人：{from_email}</p>
                <p>送出時間（UTC）：{requested_at.isoformat()}</p>
            """,
        }

        try:
            result = await self._send_with_timeout(params)
            # 收到 Resend 成功回應後才取時間：代表 Resend 受理時間（SDK 不回傳 provider 時間戳）
            accepted_at = now_utc()
            logger.info("Resend send_test_email success")
        except Exception as e:
            logger.warning("Resend send_test_email failed: {err}", err=str(e))
            raise EmailSendError(message="測試信寄送失敗，請確認 Resend 設定或稍後再試") from e

        message_id = result.get("id", "") if isinstance(result, dict) else ""

        return AdminTestEmailResult(
            to_email=to_email,
            from_email=str(from_email),
            provider_message_id=message_id,
            sent_at=accepted_at,
        )

    @staticmethod
    async def _send_with_timeout(params: dict[str, Any]) -> Any:
        """resend 是同步 SDK，以 to_thread 執行並設整體逾時；逾時的 TimeoutError 由呼叫端轉成 EmailSendError。"""
        async with asyncio.timeout(_RESEND_TIMEOUT_SECONDS):
            return await asyncio.to_thread(resend.Emails.send, cast(Any, params))
