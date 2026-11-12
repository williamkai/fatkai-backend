"""第三方服務 client 的依賴組裝。"""

from typing import Annotated

from fastapi import Depends

from app.integrations.google.oauth import GoogleOAuthClient
from app.integrations.resend.client import ResendClient
from app.integrations.turnstile.client import TurnstileClient


def get_turnstile_client() -> TurnstileClient:
    return TurnstileClient()


TurnstileClientDep = Annotated[TurnstileClient, Depends(get_turnstile_client)]


def get_resend_client() -> ResendClient:
    return ResendClient()


ResendClientDep = Annotated[ResendClient, Depends(get_resend_client)]


def get_google_oauth_client() -> GoogleOAuthClient:
    return GoogleOAuthClient()


GoogleOAuthClientDep = Annotated[GoogleOAuthClient, Depends(get_google_oauth_client)]
