from typing import Any, cast

from app.api.v1.docs.base_doc import doc_from_exc
from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES
from app.core.exceptions import NotFoundError

LIST_SUMMARY = "Shipping Method 列表（免登入）"
LIST_DESC = "回傳啟用且未刪除的 Shipping Method，依 sort_order、id 遞增；Admin 維護的受限靜態集合，不分頁。"
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    PUBLIC_BASE_RESPONSES | doc_from_exc(NotFoundError, description="此環境未提供 Shop"),
)
