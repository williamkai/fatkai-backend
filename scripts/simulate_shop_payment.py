"""以設定中的金鑰模擬綠界通知：python -m scripts.simulate_shop_payment TRADE_NO。"""

import argparse
import asyncio
from typing import Literal
from uuid import uuid4

import httpx

from app.core.config import settings
from app.core.exceptions import AppExceptionError, BusinessError, NotFoundError, ServiceUnavailableError
from app.database.postgres import AsyncSessionLocal, engine
from app.features.shop.constants import PAYMENT_NOTIFY_PATH
from app.features.shop.models import Payment
from app.features.shop.repositories.payment_repo import PaymentRepository
from app.integrations.ecpay.payment import ECPayPaymentClient
from app.utils.date_utils import now_tpe

_DATE_FORMAT = "%Y/%m/%d %H:%M:%S"


def _notification_fields(payment: Payment, result: Literal["paid", "failed"], amount: int | None) -> dict[str, str]:
    merchant_id = settings.ecpay_payment_merchant_id
    if not merchant_id:
        raise ServiceUnavailableError(message="線上付款尚未設定")
    trade_at = now_tpe().strftime(_DATE_FORMAT)
    return {
        "MerchantID": merchant_id,
        "MerchantTradeNo": payment.merchant_trade_no,
        "StoreID": "",
        "RtnCode": "1" if result == "paid" else "10100001",
        "RtnMsg": "本機模擬付款成功" if result == "paid" else "本機模擬付款失敗",
        "TradeNo": f"SIM{uuid4().hex[:17]}",
        "TradeAmt": str(payment.amount if amount is None else amount),
        "PaymentDate": trade_at if result == "paid" else "",
        "PaymentType": "Credit_CreditCard",
        "PaymentTypeChargeFee": "0",
        "TradeDate": trade_at,
        "PlatformID": "",
        "SimulatePaid": "0",
        "CustomField1": "",
        "CustomField2": "",
        "CustomField3": "",
        "CustomField4": "",
    }


async def simulate_payment(trade_no: str, result: Literal["paid", "failed"], amount: int | None) -> int:
    if settings.MODE == "production":
        raise BusinessError(message="production 禁止模擬付款通知")
    try:
        async with AsyncSessionLocal() as session:
            payment = await PaymentRepository(session).get_by_trade_no(trade_no)
            if payment is None:
                raise NotFoundError(message="找不到該 Payment")
            fields = ECPayPaymentClient().sign_notification(_notification_fields(payment, result, amount))
        url = f"{str(settings.SERVER.base_url).rstrip('/')}{settings.API_V1_STR}{PAYMENT_NOTIFY_PATH}"
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, data=fields)
        print(f"HTTP {response.status_code}\n{response.text}")
        return 0 if response.is_success else 1
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="向本機 Shop 發送已簽章的 ECPay 付款通知")
    parser.add_argument("trade_no", help="Payment 的 merchant_trade_no")
    parser.add_argument("--result", choices=("paid", "failed"), default="paid")
    parser.add_argument("--amount", type=int, help="覆寫金額，供測試金額不符")
    args = parser.parse_args()
    try:
        return asyncio.run(simulate_payment(args.trade_no, args.result, args.amount))
    except AppExceptionError as error:
        print(error.message)
        return 1
    except httpx.HTTPError:
        print("無法送出本機付款通知，請確認伺服器已啟動")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
