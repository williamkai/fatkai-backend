import re
from typing import Annotated

from fastapi import APIRouter, Form
from starlette.responses import PlainTextResponse, RedirectResponse

from app.api.dependencies import PaymentServiceDep, ShopPaymentNotifyRateLimitDep
from app.api.v1.docs.shop import payment as payment_doc
from app.core.config import settings
from app.features.shop.constants import (
    ORDER_NUMBER_ALPHABET,
    ORDER_NUMBER_PREFIX,
    ORDER_NUMBER_RANDOM_LENGTH,
    PAYMENT_RETURN_PARAM,
    PAYMENT_RETURN_PATH,
    PAYMENT_RETURN_VALUE,
)
from app.features.shop.schemas.payment_schema import PaymentNotifyForm, PaymentResultForm
from app.integrations.ecpay.payment import PAYMENT_NOTIFICATION_ACK

router = APIRouter()


# Public：綠界伺服器以簽章驗證通知來源，不會攜帶 User Cookie。
@router.post(
    "/notify",
    response_class=PlainTextResponse,
    summary=payment_doc.NOTIFY_SUMMARY,
    description=payment_doc.NOTIFY_DESC,
    responses=payment_doc.NOTIFY_RESPONSES,
)
async def payment_notify(
    obj_in: Annotated[PaymentNotifyForm, Form()], service: PaymentServiceDep, _: ShopPaymentNotifyRateLimitDep
) -> PlainTextResponse:
    await service.handle_notification(obj_in.model_dump())
    return PlainTextResponse(PAYMENT_NOTIFICATION_ACK)


# Public：綠界透過瀏覽器跨站 POST 導回，不能依賴 User Cookie。
@router.post(
    "/result",
    response_class=RedirectResponse,
    status_code=303,
    summary=payment_doc.RESULT_SUMMARY,
    description=payment_doc.RESULT_DESC,
    responses=payment_doc.RESULT_RESPONSES,
)
async def payment_result(
    obj_in: Annotated[PaymentResultForm, Form()], _: ShopPaymentNotifyRateLimitDep
) -> RedirectResponse:
    return RedirectResponse(_payment_return_url(obj_in.MerchantTradeNo), status_code=303)


# ─────────────────────────────────────────────────────────────────────────────
def _payment_return_url(trade_no: str | None) -> str:
    """只依格式推導 Order 編號；瀏覽器回傳不作為付款證明。"""
    base = f"{str(settings.FRONTEND_URL).rstrip('/')}{PAYMENT_RETURN_PATH}"
    pattern = rf"{ORDER_NUMBER_PREFIX}[0-9]{{8}}[{ORDER_NUMBER_ALPHABET}]{{{ORDER_NUMBER_RANDOM_LENGTH}}}[0-9]{{2}}"
    if trade_no is not None and re.fullmatch(pattern, trade_no):
        return f"{base}/{trade_no[:-2]}?{PAYMENT_RETURN_PARAM}={PAYMENT_RETURN_VALUE}"
    return base
