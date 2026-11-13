"""第三方服務 client 的依賴組裝。"""

from typing import Annotated

from fastapi import Depends

from app.integrations.ecpay.logistics import ECPayLogisticsClient
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.integrations.google.oauth import GoogleOAuthClient
from app.integrations.resend.client import ResendClient
from app.integrations.turnstile.client import TurnstileClient
from app.integrations.webpush.client import WebPushClient


def get_turnstile_client() -> TurnstileClient:
    return TurnstileClient()


TurnstileClientDep = Annotated[TurnstileClient, Depends(get_turnstile_client)]


def get_resend_client() -> ResendClient:
    return ResendClient()


ResendClientDep = Annotated[ResendClient, Depends(get_resend_client)]


def get_google_oauth_client() -> GoogleOAuthClient:
    return GoogleOAuthClient()


GoogleOAuthClientDep = Annotated[GoogleOAuthClient, Depends(get_google_oauth_client)]


def get_webpush_client() -> WebPushClient:
    return WebPushClient()


WebPushClientDep = Annotated[WebPushClient, Depends(get_webpush_client)]


def get_ecpay_logistics_client() -> ECPayLogisticsClient:
    return ECPayLogisticsClient()


ECPayLogisticsClientDep = Annotated[ECPayLogisticsClient, Depends(get_ecpay_logistics_client)]


def get_ecpay_payment_client() -> ECPayPaymentClient:
    return ECPayPaymentClient()


ECPayPaymentClientDep = Annotated[ECPayPaymentClient, Depends(get_ecpay_payment_client)]
