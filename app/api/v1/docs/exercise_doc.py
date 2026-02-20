# app/api/v1/docs/exercise_doc.py
from app.api.v1.docs.base_doc import NOT_FOUND_ERROR_404, PERMISSION_ERROR_403

EXERCISE_RESPONSES = NOT_FOUND_ERROR_404 | PERMISSION_ERROR_403

SEARCH_SUMMARY = "搜尋健身動作庫"
SEARCH_DESC = """
## 功能說明
支援多維度搜尋健身動作。

## 參數說明
- **scope**: 搜尋範圍 (smart: 智慧過濾, mine: 我的, all: 全部)
"""

CREATE_SUMMARY = "建立新動作"
GET_SUMMARY = "取得單一動作詳情"
UPDATE_SUMMARY = "修改動作資訊"
DELETE_SUMMARY = "刪除動作 (軟刪除)"
