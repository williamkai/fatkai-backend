from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import ConflictError, NotFoundError

LIST_SUMMARY = "[Admin] 查詢食物分類"
LIST_DESC = """
回傳全部食物分類（含已停用），受限靜態集合，不分頁。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

CREATE_SUMMARY = "[Admin] 建立食物分類"
CREATE_DESC = """
建立食物分類。`code` 為穩定代碼，建立後不可修改；`code` 與 `name`（不分大小寫）不可重複。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(ConflictError, description="代碼或名稱重複", examples={"重複": "分類代碼或名稱已存在"}),
)

PATCH_SUMMARY = "[Admin] 更新食物分類"
PATCH_DESC = """
更新名稱、排序或啟用狀態（`code` 不可改）。停用後不可再被食物選用，既有食物不受影響。
"""
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到分類", examples={"不存在": "找不到該分類"})
    | doc_from_exc(ConflictError, description="名稱重複", examples={"重複": "分類代碼或名稱已存在"}),
)

DELETE_SUMMARY = "[Admin] 刪除食物分類"
DELETE_DESC = """
軟刪除。仍有食物使用時拒絕，請改為停用。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到分類", examples={"不存在": "找不到該分類"})
    | doc_from_exc(
        ConflictError, description="仍被食物使用", examples={"使用中": "仍有食物使用此分類，無法刪除；請改為停用"}
    ),
)
