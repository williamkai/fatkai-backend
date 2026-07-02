from __future__ import annotations

import asyncio
from typing import Any, cast

import resend
from loguru import logger

from app.core.config import settings
from app.core.exceptions import EmailSendError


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
                <p>請點擊以下連結完成信箱驗證：</p>
                <p><a href="{verify_link}">{verify_link}</a></p>
                <p>若非本人操作，請忽略此信。</p>
            """,
        }

        try:
            # 因為 resend 是同步函式，我們用 to_thread 跑在背景，避免卡住 FastAPI
            await asyncio.to_thread(resend.Emails.send, cast(Any, params))
            logger.info("Resend send_email success")
        except Exception as e:
            logger.warning("Resend send_email failed: {err}", err=str(e))
            raise EmailSendError() from e
