"""預算期間起訖日計算（無 DB）。"""

from calendar import monthrange
from datetime import date, timedelta

from app.shared.constants import FinanceBudgetPeriodType
from app.utils.date_utils import today_tpe


def get_current_period(period_type: str, billing_start_day: int, today: date | None = None) -> tuple[date, date]:
    """
    依據 period_type 與 billing_start_day 計算「目前這期」的起訖日。

    FinanceBudgetService._build_summary 依此算出「本期」後，再對 expense 交易加總。
    與 Dashboard 的日曆月統計無關。billing_start_day 在 yearly 模式下代表起算月份（1~12）。
    """
    if today is None:
        today = today_tpe()

    if period_type == FinanceBudgetPeriodType.MONTHLY:
        return _monthly_period(billing_start_day, today)
    if period_type == FinanceBudgetPeriodType.YEARLY:
        return _yearly_period(billing_start_day, today)

    return _monthly_period(billing_start_day, today)


def _safe_date(year: int, month: int, day: int) -> date:
    """建立日期，若 day 超出該月份最大天數則夾至月底。"""
    max_day = monthrange(year, month)[1]
    return date(year, month, min(day, max_day))


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    """將年月平移指定月份數。"""
    year_delta, zero_based_month = divmod(month - 1 + offset, 12)
    return year + year_delta, zero_based_month + 1


def _monthly_period(billing_start_day: int, today: date) -> tuple[date, date]:
    """計算月週期起訖日。"""
    day = max(1, min(billing_start_day, 31))
    current_candidate = _safe_date(today.year, today.month, day)

    if current_candidate <= today:
        period_start = current_candidate
    else:
        prev_year, prev_month = _shift_month(today.year, today.month, -1)
        period_start = _safe_date(prev_year, prev_month, day)

    next_year, next_month = _shift_month(period_start.year, period_start.month, 1)
    next_start = _safe_date(next_year, next_month, day)
    period_end = next_start - timedelta(days=1)
    return period_start, period_end


def _yearly_period(billing_start_month: int, today: date) -> tuple[date, date]:
    """計算年週期起訖日。billing_start_day 在 yearly 模式下代表起算月份（1~12）。"""
    month = max(1, min(billing_start_month, 12))

    period_start = date(today.year, month, 1) if today.month >= month else date(today.year - 1, month, 1)

    period_end = date(period_start.year + 1, month, 1) - timedelta(days=1)
    return period_start, period_end
