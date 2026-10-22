from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import EmailSendError
from app.core.exceptions.types import RateLimitError

# =========================================
#  Test Send API (寄送測試信)
# =========================================
TEST_SEND_SUMMARY = "[Admin] 寄送測試信件"
TEST_SEND_DESC = """
## 功能說明
Admin 指定任一收件信箱，用目前的 Resend 設定（`RESEND_API_KEY`、`RESEND_FROM_EMAIL`）寄出一封測試信。

用於換網域或調整寄件網域後，快速確認 Resend 寄件設定與 DNS 是否仍正常，
不需要另外註冊帳號、走完整驗證信流程來間接測試。

## 回應欄位
- `provider_message_id`：Resend 回傳的訊息 ID，可到 Resend Dashboard 對照寄送紀錄
- `sent_at`：Resend 受理時間（UTC），即本服務收到 Resend 成功回應的時間；不是收件端實際投遞時間

## 限制
- 未設定 `RESEND_API_KEY` 或 `RESEND_FROM_EMAIL` 時直接回傳寄送失敗（不會靜默略過）
- 呼叫頻率有限流，避免誤觸或濫用消耗 Resend 額度
"""
TEST_SEND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(
        EmailSendError,
        description="Resend 未設定或寄送失敗",
        examples={
            "未設定": "Resend 尚未設定 API Key 或寄件人信箱，請確認環境變數",
            "寄送失敗": "測試信寄送失敗，請確認 Resend 設定或稍後再試",
        },
    )
    | doc_from_exc(RateLimitError, description="測試信寄送次數超過限制"),
)
