"""Finance feature 純 helper（無 DB、無 session）。"""

from calendar import monthrange
from datetime import date, timedelta

from app.core.exceptions import BusinessError
from app.features.finance.schemas.options_schema import FinanceOptionsRead
from app.shared.constants import (
    FinanceAccountNature,
    FinanceAccountType,
    FinanceBudgetPeriodType,
    FinanceCategoryType,
    FinanceGoalStatus,
    FinanceTransactionType,
)
from app.utils.date_utils import today_tpe

# --- 靜態選項組裝 ---


def build_finance_options() -> FinanceOptionsRead:
    """從常數組裝記帳選項列表（無 DB）。"""
    return FinanceOptionsRead(
        account_types=[t.value for t in FinanceAccountType],
        account_natures=[n.value for n in FinanceAccountNature],
        category_types=[t.value for t in FinanceCategoryType],
        transaction_types=[t.value for t in FinanceTransactionType],
        budget_period_types=[t.value for t in FinanceBudgetPeriodType],
        goal_statuses=[s.value for s in FinanceGoalStatus],
    )


def expected_category_type_for_transaction(transaction_type: str) -> str | None:
    """income / expense 交易對應的分類類型；transfer / adjustment 不綁分類。"""
    mapping: dict[str, str] = {
        FinanceTransactionType.INCOME.value: FinanceCategoryType.INCOME.value,
        FinanceTransactionType.EXPENSE.value: FinanceCategoryType.EXPENSE.value,
    }
    return mapping.get(transaction_type)


def build_budget_category_rollup_ids(
    category_id: int,
    child_ids_by_parent: dict[int, list[int]],
) -> list[int]:
    """預算摘要用：父分類展開為 [parent, ...children]；葉子分類維持 [category_id]。"""
    child_ids = child_ids_by_parent.get(category_id, [])
    if not child_ids:
        return [category_id]
    return [category_id, *child_ids]


def assert_no_overlapping_budget_categories(
    category_ids: list[int],
    child_ids_by_parent: dict[int, list[int]],
) -> None:
    """同一預算不可同時綁定父分類與其直接子分類（避免摘要總計重複計算）。"""
    id_set = set(category_ids)
    child_to_parent: dict[int, int] = {
        child_id: parent_id for parent_id, children in child_ids_by_parent.items() for child_id in children
    }
    for category_id in category_ids:
        parent_id = child_to_parent.get(category_id)
        if parent_id is not None and parent_id in id_set:
            msg = "同一預算不可同時設定父分類與其子分類"
            raise BusinessError(message=msg)
        for child_id in child_ids_by_parent.get(category_id, []):
            if child_id in id_set:
                msg = "同一預算不可同時設定父分類與其子分類"
                raise BusinessError(message=msg)


# --- 預算期間起訖日 ---


def get_current_period(period_type: str, billing_start_day: int, today: date | None = None) -> tuple[date, date]:
    """
    依據 period_type 與 billing_start_day 計算「目前這期」的起訖日。

    FinanceBudgetService._build_summary 依此算出「本期」後，再對 expense 交易加總。
    與 Dashboard 的日曆月統計無關。billing_start_day 在 yearly 模式下代表起算月份（1~12）。

    Args:
        period_type: FinanceBudgetPeriodType 值 ("monthly" / "yearly")
        billing_start_day:
            - monthly: 1~31，每月起算日
            - yearly:  1~12，起算月份
        today: 基準日期（預設使用台北曆日 today_tpe()）

    Returns:
        (period_start, period_end) 含頭含尾的 date tuple
    """
    if today is None:
        today = today_tpe()

    if period_type == FinanceBudgetPeriodType.MONTHLY:
        return _monthly_period(billing_start_day, today)
    if period_type == FinanceBudgetPeriodType.YEARLY:
        return _yearly_period(billing_start_day, today)

    # 未知類型退回月週期
    return _monthly_period(billing_start_day, today)


def _safe_date(year: int, month: int, day: int) -> date:
    """建立日期，若 day 超出該月份最大天數則夾至月底。"""
    max_day = monthrange(year, month)[1]
    return date(year, month, min(day, max_day))


def _monthly_period(billing_start_day: int, today: date) -> tuple[date, date]:
    """
    計算月週期起訖日。

    範例（billing_start_day=5）：
      - 今天 2026-05-24 → 2026-05-05 ~ 2026-06-04
      - 今天 2026-05-03 → 2026-04-05 ~ 2026-05-04
    """
    day = max(1, min(billing_start_day, 31))

    # 判斷今天是否已過本月起算日
    if today.day >= day:
        period_start = _safe_date(today.year, today.month, day)
    else:
        # 往前一個月
        if today.month == 1:
            prev_year, prev_month = today.year - 1, 12
        else:
            prev_year, prev_month = today.year, today.month - 1
        period_start = _safe_date(prev_year, prev_month, day)

    # 結束日 = 下一個起算日的前一天
    if period_start.month == 12:
        next_start = _safe_date(period_start.year + 1, 1, day)
    else:
        next_start = _safe_date(period_start.year, period_start.month + 1, day)

    period_end = next_start - timedelta(days=1)
    return period_start, period_end


def _yearly_period(billing_start_month: int, today: date) -> tuple[date, date]:
    """
    計算年週期起訖日。billing_start_day 在 yearly 模式下代表起算月份（1~12）。

    範例（billing_start_month=4，即每年 4 月起算）：
      - 今天 2026-05-24 → 2026-04-01 ~ 2027-03-31
      - 今天 2026-02-10 → 2025-04-01 ~ 2026-03-31
    """
    month = max(1, min(billing_start_month, 12))

    period_start = date(today.year, month, 1) if today.month >= month else date(today.year - 1, month, 1)

    # 結束日 = 下一年同月 1 日的前一天
    period_end = date(period_start.year + 1, month, 1) - timedelta(days=1)
    return period_start, period_end
