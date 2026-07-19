from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import BusinessError, NotFoundError

LIST_SUMMARY = "[Admin] 查詢 FoodItem 列表"
LIST_DESC = """
查詢全部 Public 與 Private FoodItem，可依關鍵字、公開狀態及建立者 User ID 篩選。

未提供 `is_public` 時同時回傳 Public 與 Private FoodItem；所有篩選皆於資料庫分頁前套用。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422,
)

PATCH_IMAGE_SUMMARY = "[Admin] 設定 Public FoodItem 代表圖片"
PATCH_IMAGE_DESC = """
上傳並設定 Public FoodItem 的Admin-managed shared live image。

- 首次設定只指派Public root；既有空白Fork仍為空白，直到Admin執行`sync-forks`。
- 替換既有圖片時保留FileResource ID；已引用同一FileResource的Fork會立即看到新圖片。
- 本操作不會批次改寫Fork的`image_file_id`。
"""
PATCH_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到食物", examples={"不存在": "找不到該食物項目"})
    | doc_from_exc(
        BusinessError,
        description="目標或圖片不符合規則",
        examples={"非公開根項目": "僅能管理 Public FoodItem 的代表圖片"},
    ),
)

SYNC_IMAGE_SUMMARY = "[Admin] 同步 Public FoodItem 代表圖片至空白 Fork"
SYNC_IMAGE_DESC = """
把 Public FoodItem 的shared live image批次指派給 `image_file_id IS NULL` 的既有 Private Fork。

已有圖片的 Private Fork 不會被重新指派；重複執行時只會處理仍為空白的 Fork。
完成指派後，未來Admin替換同一FileResource時，該Fork會立即看到最新圖片。
"""
SYNC_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | doc_from_exc(NotFoundError, description="找不到食物", examples={"不存在": "找不到該食物項目"})
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="公開食物尚無代表圖片",
        examples={"尚未設定": "Public FoodItem 尚未設定代表圖片"},
    ),
)
