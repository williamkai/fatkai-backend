"""calorie_target_from_snapshot 純函式測試。"""

from decimal import Decimal

import pytest

from app.features.health.utils.metric_targets import calorie_target_from_snapshot


@pytest.mark.unit
def test_calorie_target_from_snapshot_given_positive_target_will_prefer_target() -> None:
    assert calorie_target_from_snapshot(Decimal("1800"), Decimal("2000")) == Decimal("1800")


@pytest.mark.unit
def test_calorie_target_from_snapshot_given_null_target_will_fallback_to_tdee() -> None:
    assert calorie_target_from_snapshot(None, Decimal("2000")) == Decimal("2000")


@pytest.mark.unit
def test_calorie_target_from_snapshot_given_zero_target_will_not_fallback_to_tdee() -> None:
    """target_calories=0 是合法計算結果，不可被 truthiness 誤判成未設定而改用 tdee。"""
    assert calorie_target_from_snapshot(Decimal("0"), Decimal("2000")) == Decimal("0")


@pytest.mark.unit
def test_calorie_target_from_snapshot_given_both_null_will_return_none() -> None:
    assert calorie_target_from_snapshot(None, None) is None
