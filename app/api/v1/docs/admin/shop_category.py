from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import ConflictError, NotFoundError

_NOT_FOUND = doc_from_exc(
    NotFoundError, description="找不到分類，或此環境未提供 Shop", examples={"不存在": "找不到該分類"}
)

LIST_SUMMARY = "[Admin] 查詢商品分類"
LIST_DESC = """
回傳全部商品分類（含已停用），受限靜態集合，不分頁。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES)

CREATE_SUMMARY = "[Admin] 建立商品分類"
CREATE_DESC = """
建立商品分類。`name`（不分大小寫）不可重複。
"""
CREATE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(ConflictError, description="名稱重複", examples={"重複": "分類名稱已存在"}),
)

PATCH_SUMMARY = "[Admin] 更新商品分類"
PATCH_DESC = """
更新名稱、排序或啟用狀態。停用後前台不顯示該分類與其商品，也不可再被商品選用。
"""
PATCH_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(ConflictError, description="名稱重複", examples={"重複": "分類名稱已存在"}),
)

DELETE_SUMMARY = "[Admin] 刪除商品分類"
DELETE_DESC = """
刪除分類。仍有商品（含已刪除的商品）指向它時拒絕，請改為停用。
"""
DELETE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | _NOT_FOUND
    | doc_from_exc(
        ConflictError, description="仍被商品使用", examples={"使用中": "仍有商品使用此分類，無法刪除；請改為停用"}
    ),
)
