from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422
from app.api.v1.docs.finance._shared import BASE_RESPONSES

DASHBOARD_SUMMARY = "財務儀表板"
DASHBOARD_DESC = """
## 功能說明
一次性整合取得財務概覽資料，包含：
- **淨資產**：資產帳戶總和 - 負債帳戶總和
- **本月收支**：本月收入、支出與結餘
- **所有帳戶**：含最新餘額
- **近期交易**：最近 5 筆
- **預算摘要**：所有啟用中預算的本期執行狀況
- **進行中目標**：達成進度
"""

MONTHLY_REPORT_SUMMARY = "月收支報表"
MONTHLY_REPORT_DESC = """
## 功能說明
取得指定年月的收入與支出分類佔比，適合用於圓餅圖視覺化。
"""

TREND_REPORT_SUMMARY = "月趨勢報表"
TREND_REPORT_DESC = """
## 功能說明
取得最近 N 個月的收支趨勢，適合用於折線圖或長條圖。
預設取最近 6 個月，最多 24 個月。
"""

REPORT_RESPONSES = cast(dict[int | str, dict[str, Any]], BASE_RESPONSES | VALIDATION_ERROR_422)
