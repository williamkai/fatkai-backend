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
上傳並設定 Public Exercise 的Admin-managed shared live image。

- 首次設定只指派Public root；既有空白Fork仍為空白，直到Admin執行`sync-forks`。
- 替換既有圖片時保留FileResource ID；已引用同一FileResource的Fork會立即看到新圖片。
- 本操作不會批次改寫Fork的`image_file_id`。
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
把 Public Exercise 的shared live image批次指派給 `image_file_id IS NULL` 的既有 Private Fork。

已有圖片的 Private Fork 不會被重新指派；重複執行時只會處理仍為空白的 Fork。
完成指派後，未來Admin替換同一FileResource時，該Fork會立即看到最新圖片。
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

BULK_SYNC_IMAGE_SUMMARY = "[Admin] 批量同步全部 Public Exercise 代表圖片至空白 Fork"
BULK_SYNC_IMAGE_DESC = """
掃描全部 Public Exercise，把代表圖片（shared live image）補給其底下 `image_file_id IS NULL` 的 Private Fork；
以單一 SQL 完成並只 commit 一次。

- 已有圖片的 Fork 不會被重新指派；沒有代表圖片的 Public Exercise 會被略過，不會報錯。
- `dry_run=true` 只回傳將更新的 Fork 數，不寫入。
- 重複執行是安全的，只會處理仍為空白的 Fork。
"""
BULK_SYNC_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422,
)
