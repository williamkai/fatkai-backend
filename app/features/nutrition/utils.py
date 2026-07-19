from decimal import Decimal


def nutrition_numeric_fits(value: Decimal, maximum: Decimal) -> bool:
    """檢查 Decimal 是否為 finite 且可由對應 Nutrition Numeric 欄位表示。"""
    return value.is_finite() and abs(value) <= maximum
