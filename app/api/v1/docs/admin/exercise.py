from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import BusinessError, NotFoundError

LIST_SUMMARY = "[Admin] 列出全域 Exercise"
LIST_DESC = """
分頁列出全域 Exercise，包含 Public Exercise 與所有 User 的 Private Fork。

可使用 `is_public` 篩選公開狀態、`creator_id` 篩選建立者，或以 `keyword`
搜尋名稱、訓練部位與動作類型。未提供篩選條件時回傳全部未刪除資料。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422,
)

PATCH_IMAGE_SUMMARY = "[Admin] 設定 Public Exercise 代表圖片"
PATCH_IMAGE_DESC = """
上傳並設定 Public Exercise 的代表圖片。本操作只管理公開資源本身，不同步既有 Private Fork。

若公開資源已有代表圖片，系統會保留 FileResource ID 並替換實體圖片。
"""
PATCH_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到動作", examples={"不存在": "找不到該動作項目"})
    | doc_from_exc(
        BusinessError,
        description="目標或圖片不符合規則",
        examples={"非公開根項目": "僅能管理 Public Exercise 的代表圖片"},
    ),
)

SYNC_IMAGE_SUMMARY = "[Admin] 同步 Public Exercise 代表圖片至空白 Fork"
SYNC_IMAGE_DESC = """
把 Public Exercise 的代表圖片批次指派給 `image_file_id IS NULL` 的既有 Private Fork。

已有圖片的 Private Fork 不會被修改；重複執行時只會處理仍為空白的 Fork。
"""
SYNC_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到動作", examples={"不存在": "找不到該動作項目"})
    | doc_from_exc(
        BusinessError,
        description="公開動作尚無代表圖片",
        examples={"尚未設定": "Public Exercise 尚未設定代表圖片"},
    ),
)
