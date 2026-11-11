from typing import Any

from app.api.v1.docs.shop._shared import PUBLIC_BASE_RESPONSES

LIST_SUMMARY = "商品分類列表（免登入）"
LIST_DESC = """
回傳啟用中的商品分類，依顯示排序；受限靜態集合，不分頁。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = PUBLIC_BASE_RESPONSES
