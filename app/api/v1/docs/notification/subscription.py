from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401, VALIDATION_ERROR_422

# =========================================
#  Subscribe API
# =========================================
SUBSCRIBE_SUMMARY = "註冊／更新 Web Push 訂閱"
SUBSCRIBE_DESC = """
## 功能說明
瀏覽器／PWA 呼叫 `PushManager.subscribe()` 取得訂閱資訊後，原樣轉送給後端保存，
後續有新訊息等事件時，後端會透過此訂閱端點推播通知，即使頁面未開啟也能收到。

`endpoint` 全站唯一：同一裝置重新訂閱（金鑰輪替）或換帳號登入時，會直接覆寫既有紀錄的歸屬。

## VAPID 公鑰
呼叫 `PushManager.subscribe()` 時所需的 `applicationServerKey`，見 `GET /options` 回應中的
`notification.vapid_public_key`；為 `null` 代表伺服器尚未啟用推播功能。
"""
SUBSCRIBE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | VALIDATION_ERROR_422,
)


# =========================================
#  Unsubscribe API
# =========================================
UNSUBSCRIBE_SUMMARY = "取消 Web Push 訂閱"
UNSUBSCRIBE_DESC = """
## 功能說明
依 `endpoint` 移除目前使用者名下的訂閱紀錄；owner-scoped，`endpoint` 不屬於自己時視同不存在，
回傳 `false` 而非錯誤。

`endpoint` 是推播服務的 capability URL，放在 **JSON body**（`{"endpoint": "..."}`），不可放 URL query，
避免被 Nginx access log 記錄。
"""
UNSUBSCRIBE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    AUTH_ERROR_401 | VALIDATION_ERROR_422,
)
