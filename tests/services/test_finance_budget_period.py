"""Finance Budget 本期日期邊界單元測試。"""

from datetime import date

import pytest

from app.features.finance.utils.budget_period import get_current_period
from app.shared.constants import FinanceBudgetPeriodType


@pytest.mark.unit
@pytest.mark.parametrize(
    ("billing_day", "today", "expected_start", "expected_end"),
    [
        (15, date(2026, 7, 14), date(2026, 6, 15), date(2026, 7, 14)),
        (15, date(2026, 7, 15), date(2026, 7, 15), date(2026, 8, 14)),
        (28, date(2026, 2, 28), date(2026, 2, 28), date(2026, 3, 27)),
        (29, date(2026, 2, 28), date(2026, 2, 28), date(2026, 3, 28)),
        (30, date(2026, 2, 28), date(2026, 2, 28), date(2026, 3, 29)),
        (31, date(2026, 2, 27), date(2026, 1, 31), date(2026, 2, 27)),
        (31, date(2026, 2, 28), date(2026, 2, 28), date(2026, 3, 30)),
        (31, date(2024, 2, 28), date(2024, 1, 31), date(2024, 2, 28)),
        (31, date(2024, 2, 29), date(2024, 2, 29), date(2024, 3, 30)),
        (31, date(2026, 4, 30), date(2026, 4, 30), date(2026, 5, 30)),
        (31, date(2026, 12, 30), date(2026, 11, 30), date(2026, 12, 30)),
        (31, date(2026, 12, 31), date(2026, 12, 31), date(2027, 1, 30)),
        (31, date(2027, 1, 30), date(2026, 12, 31), date(2027, 1, 30)),
        (31, date(2027, 1, 31), date(2027, 1, 31), date(2027, 2, 27)),
    ],
)
def test_current_period_given_monthly_billing_day_will_return_clamped_period_containing_today(
    billing_day: int,
    today: date,
    expected_start: date,
    expected_end: date,
) -> None:
    result = get_current_period(FinanceBudgetPeriodType.MONTHLY, billing_day, today)

    assert result == (expected_start, expected_end)
    assert result[0] <= today <= result[1]
