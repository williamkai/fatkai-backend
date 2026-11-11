from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import BusinessError, ConflictError, NotFoundError

_NOT_FOUND = doc_from_exc(
    NotFoundError,
    description="找不到商品、規格或圖片檔案，或此環境未提供 Shop",
    examples={"商品不存在": "找不到該商品", "規格不存在": "找不到該商品規格", "圖片不可引用": "找不到該圖片檔案"},
)
_BUSINESS = doc_from_exc(
    BusinessError,
    description="分類不可選用，或選用的檔案不是圖片",
    examples={"分類": "商品分類不存在或已停用", "非圖片": "只能選用圖片檔"},
)
_CONFLICT = doc_from_exc(ConflictError, description="規格名稱重複", examples={"重複": "規格名稱重複"})

LIST_SUMMARY = "[Admin] 查詢商品列表"
LIST_DESC = """
分頁回傳未刪除的商品（含未上架），新建立的在前；可依 `category_id`、`is_listed` 篩選。
每筆含全部未刪除的規格與圖片。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422
)

DETAIL_SUMMARY = "[Admin] 查詢單一商品"
DETAIL_DESC = """
回傳商品完整資料，含全部未刪除的規格（含未上架）與圖片。
"""
DETAIL_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND
)

CREATE_SUMMARY = "[Admin] 建立商品"
CREATE_DESC = """
建立商品，連同規格與圖片一次送出，整個建立為一個原子操作。

- `variants` 至少一筆；在清單中的位置即顯示順序。價格為新台幣整數元，至少 1 元。
- `image_file_ids` 為既有檔案的 ID（先用檔案上傳 API 取得），順序即顯示順序，第一張為封面。
  只能選用自己上傳的圖片或素材庫圖片。
- 新商品預設未上架；`category_id` 須為啟用中的分類。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND | _BUSINESS | _CONFLICT
)

PATCH_SUMMARY = "[Admin] 更新商品"
PATCH_DESC = """
更新商品；所有欄位皆選填，整個更新為一個原子操作。

- 有送 `variants` 時以送來的清單為準：帶 `id` 者更新、不帶 `id` 者新增、未出現的既有規格會被刪除。
- 有送 `image_file_ids` 時整批取代既有圖片；空陣列代表移除全部。商品原有的圖片可原樣保留。
- 未送的欄位不變。
"""
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND | _BUSINESS | _CONFLICT
)

DELETE_SUMMARY = "[Admin] 刪除商品"
DELETE_DESC = """
軟刪除商品：之後不再出現於任何清單，也不可復原；既有訂單不受影響。
暫時不販售請改用下架（`is_listed = false`）。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422 | _NOT_FOUND
)
