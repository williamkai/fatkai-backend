from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.numeric import ApiDecimal


class CategoryBreakdownItem(AutoSchema):
    """各分類金額佔比（圓餅圖用）"""

    category_id: int | None = Field(None, description="分類 ID（未分類交易為 null）")
    category_name: str = Field(..., description="分類名稱")
    category_icon: str | None = Field(None, description="分類圖示")
    category_color: str | None = Field(None, description="分類顏色")
    amount: ApiDecimal = Field(..., description="該分類總金額")
    percentage: float = Field(..., description="佔比 (%)")


class MonthlyReport(AutoSchema):
    """[報表] 單月收支分析"""

    year: int = Field(..., description="年份")
    month: int = Field(..., description="月份 (1~12)")
    total_income: ApiDecimal = Field(..., description="當月收入總計")
    total_expense: ApiDecimal = Field(..., description="當月支出總計")
    balance: ApiDecimal = Field(..., description="當月結餘（收入 - 支出）")
    income_breakdown: list[CategoryBreakdownItem] = Field(default_factory=list, description="收入來源佔比（依分類）")
    expense_breakdown: list[CategoryBreakdownItem] = Field(default_factory=list, description="支出佔比（依分類）")


class MonthTrendItem(AutoSchema):
    """月趨勢折線圖的單月資料點"""

    year: int = Field(..., description="年份")
    month: int = Field(..., description="月份")
    income: ApiDecimal = Field(..., description="該月收入")
    expense: ApiDecimal = Field(..., description="該月支出")
    balance: ApiDecimal = Field(..., description="該月結餘")


class TrendReport(AutoSchema):
    """[報表] 月趨勢（最近 N 個月）"""

    months: list[MonthTrendItem] = Field(default_factory=list, description="各月份收支趨勢資料點")


class ReportQueryParams(AutoSchema):
    """[搜尋參數] 月報表 / 趨勢查詢"""

    year: int = Field(..., ge=2000, le=2099, description="年份", examples=[2026])
    month: int = Field(..., ge=1, le=12, description="月份 (1~12)", examples=[5])


class TrendQueryParams(AutoSchema):
    """[搜尋參數] 趨勢報表查詢（最近 N 個月）"""

    months: int = Field(default=6, ge=1, le=24, description="查詢最近幾個月（最多 24 個月）")
