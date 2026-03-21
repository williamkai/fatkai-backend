from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

from loguru import logger

from app.core.config import settings


class ResendEmailSender:
    """
    用 Resend 寄信（預設行為：未設定 API Key 則只 log，不拋錯）。
    """

    async def send_verification_email(self, to_email: str, verify_link: str) -> None:
        api_key = settings.resend.api_key
        from_email = settings.resend.from_email
        api_url = settings.resend.api_url

        if not api_key or not from_email:
            logger.info(
                "Email verify 未寄出：尚未設定 RESEND (api_key/from_email)。to={to} link={link}",
                to=to_email,
                link=verify_link,
            )
            return

        subject = "請確認你的信箱"

        html = f"""
        <p>您好，</p>
        <p>請點擊以下連結完成信箱驗證：</p>
        <p><a href="{verify_link}">{verify_link}</a></p>
        <p>若非本人操作，請忽略此信。</p>
        """
        text = f"請確認你的信箱：{verify_link}"

        payload = {
            "from": str(from_email),
            "to": to_email,
            "subject": subject,
            "html": html,
            "text": text,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        await asyncio.to_thread(self._post_json, api_url, payload, headers)

    def _post_json(self, url: str, payload: dict, headers: dict[str, str]) -> None:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310

        try:
            with urllib.request.urlopen(request, timeout=15) as resp:  # noqa: S310
                resp_body = resp.read().decode("utf-8", errors="replace")
                logger.info("Resend send_email success status={status}", status=resp.status)
                logger.debug("Resend response: {body}", body=resp_body)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            logger.warning("Resend send_email HTTPError code={code} body={body}", code=e.code, body=body)
        except urllib.error.URLError as e:
            logger.warning("Resend send_email URLError reason={reason}", reason=str(e))
