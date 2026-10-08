from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], AUTH_ERROR_401)

ALL_OPTIONS_SUMMARY = "取得全站靜態選項"
ALL_OPTIONS_DESC = """
## 功能說明
回傳各業務模組的靜態選項（目前含 `finance`、`notification`、`nutrition`），供前端表單、下拉選單與推播訂閱使用。
值列表來自後端 `shared.constants`，新增 enum 後前端無需改常數即可取得最新選項。

## 回應結構
- `finance`：帳戶類型、帳戶性質、分類類型、交易類型、預算週期、目標狀態等
- `nutrition`：`vendor_channels`（廠商通路類型）與 `allergens`（過敏原），每項為 `{value, label}`，
  `value` 是 API 傳遞的代碼、`label` 是中文顯示名稱；`FoodRead.allergens` 與廠商的 `channel` 都是這裡的 `value`
- `notification`：`vapid_public_key` 為前端訂閱 Web Push 時的 `applicationServerKey`；
  為 `null` 代表後端未設定 VAPID，推播功能尚未啟用
"""

FINANCE_OPTIONS_SUMMARY = "取得記帳模組靜態選項"
FINANCE_OPTIONS_DESC = """
## 功能說明
僅回傳記帳（finance）相關 enum 選項，等同 `GET /options/` 回應中的 `finance` 區塊。
"""
