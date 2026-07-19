from decimal import Decimal

from app.features.finance.constants import FINANCE_AMOUNT_MAX, FINANCE_AMOUNT_PLACES
from app.shared.numeric import decimal_round, to_decimal


def normalize_finance_amount(value: Decimal) -> Decimal:
    """依Finance Numeric columns正規化為兩位小數。"""
    return decimal_round(to_decimal(value), FINANCE_AMOUNT_PLACES)


def finance_amount_fits(value: Decimal) -> bool:
    """檢查Decimal是否為finite且可由Numeric(14,2)表示。"""
    return value.is_finite() and abs(value) <= FINANCE_AMOUNT_MAX
