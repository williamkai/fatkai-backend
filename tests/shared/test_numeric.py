"""shared.numeric 精度工具單元測試。"""

from decimal import Decimal

import pytest

from app.shared.numeric import (
    decimal_round,
    normalize_decimal_places,
    round_logged_nutrients,
    to_decimal,
)


@pytest.mark.unit
def test_round_logged_nutrients_given_fractional_input_will_match_daily_summary_precision() -> None:
    """logged_* round 規則應與 diet_log_repo 日加總一致。"""
    raw = {
        "logged_calories": Decimal("49.95"),
        "logged_protein": Decimal("15.165"),
        "logged_fat": Decimal("8.3325"),
        "logged_carbs": Decimal("30.006"),
        "logged_sodium": Decimal("75.6"),
    }
    out = round_logged_nutrients(raw)
    assert out["logged_calories"] == Decimal("50.0")
    assert out["logged_protein"] == Decimal("15.17")
    assert out["logged_fat"] == Decimal("8.33")
    assert out["logged_carbs"] == Decimal("30.01")
    assert out["logged_sodium"] == Decimal("76")


@pytest.mark.unit
def test_decimal_round_given_plate_weight_will_preserve_two_decimals() -> None:
    """22.5 kg 片重量應精確保留 2 位小數。"""
    assert decimal_round(to_decimal("22.5"), 2) == Decimal("22.50")


@pytest.mark.unit
def test_to_decimal_given_sql_sum_will_avoid_float_drift() -> None:
    """SQL 聚合結果轉 Decimal 不經 float 中間層。"""
    assert to_decimal(Decimal("123.45")) == Decimal("123.45")
    assert to_decimal("99.99") == Decimal("99.99")


@pytest.mark.unit
def test_normalize_decimal_places_given_excess_precision_will_round_half_up() -> None:
    assert normalize_decimal_places(Decimal("1.23456"), 2) == Decimal("1.23")
    assert normalize_decimal_places(Decimal("1.235"), 2) == Decimal("1.24")
    assert normalize_decimal_places(Decimal("10.05"), 1) == Decimal("10.1")
    assert normalize_decimal_places(Decimal("75.6"), 0) == Decimal("76")


@pytest.mark.unit
def test_decimal_round_given_finance_amount_will_quantize_to_two_places() -> None:
    """金融金額四捨五入至 2 位小數。"""
    assert decimal_round(Decimal("10.005"), 2) == Decimal("10.01")
    assert decimal_round(Decimal("10.004"), 2) == Decimal("10.00")
