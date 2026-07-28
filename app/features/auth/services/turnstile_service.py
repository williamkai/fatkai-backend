"""Cloudflare Turnstile 伺服器端驗證（siteverify）。"""

import httpx

from app.core.config import settings
from app.core.exceptions.types import ExternalServiceError, TurnstileUnavailableError, TurnstileVerificationError

_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
_TIMEOUT_SEC = 10.0


class TurnstileService:
    """呼叫 Cloudflare siteverify，不存狀態。"""

    async def verify(self, *, token: str, remote_ip: str) -> None:
        if not settings.TURNSTILE_ENABLED:
            return
        if not token or not token.strip():
            raise TurnstileVerificationError(message="缺少人機驗證權杖")
        secret = settings.TURNSTILE_SECRET_KEY
        if not secret:
            raise ExternalServiceError(message="Turnstile 未正確設定")

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SEC) as client:
                resp = await client.post(
                    _SITEVERIFY_URL,
                    data={
                        "secret": secret,
                        "response": token.strip(),
                        "remoteip": remote_ip,
                    },
                )
            resp.raise_for_status()
            payload = resp.json()
        except (httpx.HTTPError, ValueError) as e:
            raise TurnstileUnavailableError() from e

        if payload.get("success") is True:
            return
        codes = payload.get("error-codes", [])
        raise TurnstileVerificationError(
            message="人機驗證失敗，請重新驗證",
            data={"error_codes": codes} if codes else None,
        )
