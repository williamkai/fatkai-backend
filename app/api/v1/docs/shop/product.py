from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES
from app.core.exceptions import NotFoundError

LIST_SUMMARY = "商品列表（免登入）"
LIST_DESC = """
分頁回傳前台可見的商品，新建立的在前；可依 `category_id` 篩選。

可見條件：已上架、未刪除、所屬分類啟用中，且至少有一筆上架中的規格。

- **`cover_image_url`**：第一張圖片；沒有圖片時為 `null`。
- **`min_price`**：上架中規格的最低價格。
- **`has_multiple_prices`**：上架中規格的價格不只一種時為 `true`，前台可顯示「起」。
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
