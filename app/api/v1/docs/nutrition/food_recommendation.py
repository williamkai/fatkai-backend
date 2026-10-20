from typing import Any, cast

from app.api.v1.docs.base_doc import doc_from_exc
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES
from app.core.exceptions.types import RateLimitError

RECOMMEND_SUMMARY = "取得食物推薦"
RECOMMEND_DESC = """
無狀態、唯讀的食物推薦；不讀取飲食紀錄，也不寫入資料庫。

目前回傳固定的空結果（`bundles`、`pools`、`warnings` 皆為空陣列）。
須持有 **FOOD_RECOMMENDATION** 模組（管理員免檢），不需要 FOOD_LIB 或 DIET_LOG。
每個 IP 每分鐘最多 10 次，超過回 429；模組被全域停用時回 503。
"""
RECOMMEND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]], BASE_RESPONSES | doc_from_exc(RateLimitError, description="呼叫次數超過限制")
)
