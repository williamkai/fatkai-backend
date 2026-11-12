from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES
from app.core.exceptions import NotFoundError
from app.features.shop.constants import PRODUCT_VARIANT_LOOKUP_MAX_IDS

LIST_SUMMARY = "商品列表（免登入）"
LIST_DESC = """
分頁回傳前台可見的商品，新建立的在前；可依 `category_id` 篩選。

可見條件：已上架、未刪除、所屬分類啟用中，且至少有一筆上架中的規格。

- **`cover_image_url`**：第一張圖片；沒有圖片時為 `null`。
- **`min_price`**：上架中規格的最低價格。
- **`has_multiple_prices`**：上架中規格的價格不只一種時為 `true`，前台可顯示「起」。
- **`category_name`**、**`description`**：分類名稱與完整純文字商品描述。
- **`variants`**：上架且未刪除的規格，欄位與順序皆與商品頁相同，可直接選擇規格加入 Cart。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], PUBLIC_BASE_RESPONSES | VALIDATION_ERROR_422
)

DETAIL_SUMMARY = "商品頁（免登入）"
DETAIL_DESC = """
回傳前台可見商品的完整資料，`variants` 只含上架中的規格。不可見或不存在的商品一律回 404。
"""
DETAIL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    PUBLIC_BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到商品", examples={"不存在或不可見": "找不到該商品"}),
)

VARIANT_LOOKUP_SUMMARY = "Cart 規格批次查詢（免登入）"
VARIANT_LOOKUP_DESC = f"""
透過重複的 `variant_ids` 查詢參數送出 1 至 {PRODUCT_VARIANT_LOOKUP_MAX_IDS} 筆正整數規格 ID，
例如 `?variant_ids=1&variant_ids=2`。此端點只讀取目前資料，不建立或儲存 Cart。

輸入集合有界，最多回傳 {PRODUCT_VARIANT_LOOKUP_MAX_IDS} 筆，因此不分頁；重複 ID 只回傳一筆，依規格 ID 升冪排列。
不存在或已實體刪除的 ID 略過；全部不存在時回傳空陣列，不對整批回 404。
既存但下架、軟刪除或分類停用的規格仍回傳目前名稱、價格、商品名稱與封面，供 Cart 顯示失效項目。

- **`is_purchasable`**：商品與規格皆未刪除且已上架，且商品分類啟用中時為 `true`。
- **`cover_image_url`**：商品第一張圖片的網址；無圖片時為 `null`。
- 此回應只供顯示；結帳仍須重算價格與驗證可購買狀態。
- `SHOP_ENABLED` 關閉時回 404。
"""
VARIANT_LOOKUP_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    PUBLIC_BASE_RESPONSES | VALIDATION_ERROR_422 | doc_from_exc(NotFoundError, description="此環境未提供 Shop"),
)
