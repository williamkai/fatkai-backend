# tests/services/test_nutrition_utils.py
"""nutrition.utils 精度輔助函式單元測試（round_logged_nutrients 原屬 shared/numeric.py，BE-08-01 移回 nutrition feature）。"""

from decimal import Decimal

import pytest

from app.features.nutrition.utils import round_logged_nutrients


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
