"""報表聚合：依交易 repo 做期間加總與分類 breakdown，再補 category 顯示名稱。

唯讀；不涉及帳戶餘額或預算寫入。
"""

from datetime import datetime
from decimal import Decimal

from app.features.finance.repositories import FinanceCategoryRepository
from app.features.finance.repositories.finance_transaction_repo import FinanceTransactionRepository
from app.features.finance.schemas.report_schema import (
    CategoryBreakdownItem,
    MonthlyReport,
    MonthTrendItem,
    TrendReport,
)
from app.shared.constants import FinanceTransactionType
from app.shared.numeric import decimal_round, to_decimal
from app.utils.date_utils import TPE_TZ, now_tpe


class GetFinanceReportUseCase:
    """月報與趨勢報表；查詢參數見 report_schema.ReportQueryParams / TrendQueryParams。"""

    def __init__(
        self,
        transaction_repo: FinanceTransactionRepository,
        category_repo: FinanceCategoryRepository,
    ) -> None:
        self.transaction_repo = transaction_repo
        self.category_repo = category_repo

    async def get_monthly_report(self, user_id: int, year: int, month: int) -> MonthlyReport:
        """產生指定月份的收支分類報表。"""
        start_dt, end_dt = _month_range(year, month)

        income_rows = await self.transaction_repo.sum_by_category_breakdown(
            user_id=user_id,
            transaction_type=FinanceTransactionType.INCOME.value,
            start_dt=start_dt,
            end_dt=end_dt,
        )
        expense_rows = await self.transaction_repo.sum_by_category_breakdown(
            user_id=user_id,
            transaction_type=FinanceTransactionType.EXPENSE.value,
            start_dt=start_dt,
            end_dt=end_dt,
        )

        total_income = sum((amt for _, amt in income_rows), Decimal("0"))
        total_expense = sum((amt for _, amt in expense_rows), Decimal("0"))

        income_breakdown = await self._build_breakdown(user_id, income_rows, total_income)
        expense_breakdown = await self._build_breakdown(user_id, expense_rows, total_expense)

        return MonthlyReport(
            year=year,
            month=month,
            total_income=decimal_round(total_income, 2),
            total_expense=decimal_round(total_expense, 2),
            balance=decimal_round(total_income - total_expense, 2),
            income_breakdown=income_breakdown,
            expense_breakdown=expense_breakdown,
        )

    async def get_trend_report(self, user_id: int, months: int = 6) -> TrendReport:
        """取得最近 N 個月的收支趨勢。"""
        now = now_tpe()
        total_months_offset = (now.year * 12 + now.month - 1) - (months - 1)
        start_year = total_months_offset // 12
        start_month = total_months_offset % 12 + 1

        start_dt, _ = _month_range(start_year, start_month)
        _, end_dt = _month_range(now.year, now.month)

        income_trend = await self.transaction_repo.monthly_trend(
            user_id=user_id,
            transaction_type=FinanceTransactionType.INCOME.value,
            start_dt=start_dt,
            end_dt=end_dt,
        )
        expense_trend = await self.transaction_repo.monthly_trend(
            user_id=user_id,
            transaction_type=FinanceTransactionType.EXPENSE.value,
            start_dt=start_dt,
            end_dt=end_dt,
        )

        income_map = {(yr, mo): amt for yr, mo, amt in income_trend}
        expense_map = {(yr, mo): amt for yr, mo, amt in expense_trend}

        items: list[MonthTrendItem] = []
        yr = start_year
        mo = start_month
        for _ in range(months):
            inc = income_map.get((yr, mo), Decimal("0"))
            exp = expense_map.get((yr, mo), Decimal("0"))
            items.append(
                MonthTrendItem(
                    year=yr,
                    month=mo,
                    income=decimal_round(inc, 2),
                    expense=decimal_round(exp, 2),
                    balance=decimal_round(inc - exp, 2),
                )
            )
            mo += 1
            if mo > 12:
                mo = 1
                yr += 1

        return TrendReport(months=items)

    # ── 內部輔助 ──────────────────────────────────────────────────────────────

    async def _build_breakdown(
        self,
        user_id: int,
        rows: list[tuple[int | None, Decimal]],
        total: Decimal,
    ) -> list[CategoryBreakdownItem]:
        """將 (category_id, amount) 清單轉換為帶有分類詳情的佔比清單（一次批次查詢）。"""
        if not rows:
            return []

        category_ids = [r[0] for r in rows if r[0] is not None]
        category_map = await self.category_repo.get_by_ids_for_user(user_id, category_ids)

        items = []
        for category_id, amount in rows:
            cat = category_map.get(category_id) if category_id else None
            pct = float(decimal_round(to_decimal(amount) / to_decimal(total) * Decimal(100), 1)) if total > 0 else 0.0
            items.append(
                CategoryBreakdownItem(
                    category_id=category_id,
                    category_name=cat.name if cat else "未分類",
                    category_icon=cat.icon if cat else None,
                    category_color=cat.color if cat else None,
                    amount=decimal_round(amount, 2),
                    percentage=pct,
                )
            )
        return items


def _month_range(year: int, month: int) -> tuple[datetime, datetime]:
    """回傳指定月份的半開區間 [start, end)（台北時區）。

    start 為當月 1 日 00:00（inclusive）；end 為下月 1 日 00:00（exclusive）。
    Repo 聚合查詢以 transaction_at >= start 且 < end 篩選。
    """
    start = datetime(year, month, 1, tzinfo=TPE_TZ)
    end = datetime(year + 1, 1, 1, tzinfo=TPE_TZ) if month == 12 else datetime(year, month + 1, 1, tzinfo=TPE_TZ)
    return start, end
