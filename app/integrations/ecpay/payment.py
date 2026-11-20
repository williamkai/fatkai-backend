"""綠界付款表單與通知的格式轉換、簽章驗證；本身不對外連線。"""

import re
from collections.abc import Mapping
from datetime import datetime

from app.core.config import settings
from app.core.exceptions import BusinessError, PaymentNotificationInvalidError, ServiceUnavailableError
from app.integrations.ecpay.schemas import PaymentForm, PaymentFormFields, PaymentNotification
from app.integrations.ecpay.signature import compute_check_mac_value, verify_check_mac_value
from app.utils.date_utils import TPE_TZ, UTC_TZ, to_tpe_datetime

PAYMENT_NOTIFICATION_ACK = "1|OK"
_PAYMENT_TYPE = "aio"
_CHOOSE_PAYMENT = "Credit"
_ENCRYPT_TYPE = 1
_PAYMENT_DATE_FORMAT = "%Y/%m/%d %H:%M:%S"
_SUCCESS_RTN_CODE = 1
_SIMULATED_PAID = 1


class ECPayPaymentClient:
    """只處理綠界金流協定，不持有交易狀態或判斷業務結果。"""

    def build_checkout_form(  # noqa: PLR0913
        self,
        *,
        trade_no: str,
        trade_at: datetime,
        amount: int,
        description: str,
        item_name: str,
        return_url: str,
        order_result_url: str,
    ) -> PaymentForm:
        merchant_id = settings.ecpay_payment_merchant_id
        hash_key = settings.ecpay_payment_hash_key
        hash_iv = settings.ecpay_payment_hash_iv
        if not merchant_id or not hash_key or not hash_iv:
            raise ServiceUnavailableError(message="線上付款尚未設定")
        params = {
            "MerchantID": merchant_id,
            "MerchantTradeNo": trade_no,
            "MerchantTradeDate": self._format_trade_at(trade_at),
            "PaymentType": _PAYMENT_TYPE,
            "TotalAmount": str(amount),
            "TradeDesc": description,
            "ItemName": item_name,
            "ReturnURL": return_url,
            "OrderResultURL": order_result_url,
            "ChoosePayment": _CHOOSE_PAYMENT,
            "EncryptType": str(_ENCRYPT_TYPE),
        }
        fields = PaymentFormFields.model_validate(
            {
                **params,
                "TotalAmount": amount,
                "EncryptType": _ENCRYPT_TYPE,
                "CheckMacValue": compute_check_mac_value(params, hash_key=hash_key, hash_iv=hash_iv),
            }
        )
        return PaymentForm(action_url=str(settings.ECPAY_PAYMENT_URL), fields=fields)

    def sign_notification(self, fields: Mapping[str, str]) -> dict[str, str]:
        """供本機模擬與測試共用，使用目前設定簽署完整原始欄位。"""
        hash_key, hash_iv = settings.ecpay_payment_hash_key, settings.ecpay_payment_hash_iv
        if not settings.ecpay_payment_merchant_id or not hash_key or not hash_iv:
            raise ServiceUnavailableError(message="線上付款尚未設定")
        return {**fields, "CheckMacValue": compute_check_mac_value(fields, hash_key=hash_key, hash_iv=hash_iv)}

    def parse_notification(self, raw: Mapping[str, str]) -> PaymentNotification:
        """先驗證完整原始欄位的簽章及商店代號，所有格式錯誤統一轉成付款通知錯誤。

        只有辨識交易與金額所需的欄位是必要的；說明性質的欄位缺少時不拒絕，
        避免一筆已付款的通知因為無關緊要的欄位而無法記錄。
        """
        merchant_id = settings.ecpay_payment_merchant_id
        hash_key = settings.ecpay_payment_hash_key
        hash_iv = settings.ecpay_payment_hash_iv
        try:
            params = dict(raw)
            if not hash_key or not hash_iv or not verify_check_mac_value(params, hash_key=hash_key, hash_iv=hash_iv):
                raise PaymentNotificationInvalidError()
            if not merchant_id or params["MerchantID"] != merchant_id:
                raise PaymentNotificationInvalidError()
            rtn_code = self._parse_integer(params["RtnCode"])
            simulated = self._parse_integer(params.get("SimulatePaid") or "0")
            if simulated not in {0, _SIMULATED_PAID}:
                raise ValueError("SimulatePaid 必須為 0 或 1")
            return PaymentNotification(
                merchant_trade_no=params["MerchantTradeNo"],
                provider_trade_no=params["TradeNo"],
                paid=rtn_code == _SUCCESS_RTN_CODE,
                rtn_code=rtn_code,
                rtn_msg=params.get("RtnMsg", ""),
                amount=self._parse_integer(params["TradeAmt"]),
                paid_at=self._parse_payment_date(params.get("PaymentDate", "")),
                payment_type=params.get("PaymentType", ""),
                simulated=simulated == _SIMULATED_PAID,
                payload={name: value for name, value in params.items() if name != "CheckMacValue"},
            )
        except (KeyError, TypeError, ValueError) as error:
            raise PaymentNotificationInvalidError() from error

    @staticmethod
    def _format_trade_at(trade_at: datetime) -> str:
        local = to_tpe_datetime(trade_at)
        if trade_at.utcoffset() is None or local is None:
            raise BusinessError(message="付款時間必須包含時區")
        return local.strftime(_PAYMENT_DATE_FORMAT)

    @staticmethod
    def _parse_integer(value: str) -> int:
        if re.fullmatch(r"-?[0-9]+", value) is None:
            raise ValueError("綠界整數欄位格式不符")
        return int(value)

    @staticmethod
    def _parse_payment_date(value: str) -> datetime | None:
        if not value:
            return None
        if re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", value) is None:
            raise ValueError("PaymentDate 格式不符")
        return datetime.strptime(value, _PAYMENT_DATE_FORMAT).replace(tzinfo=TPE_TZ).astimezone(UTC_TZ)
