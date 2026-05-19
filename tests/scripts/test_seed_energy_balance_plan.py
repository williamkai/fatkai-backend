"""seed_dev_data 能量平衡劇本單元測試。"""

from datetime import date

import pytest

from app.shared.constants import KCAL_PER_KG_FAT
from scripts.seed_dev_data import CUT_SCENARIO, build_day_plan, compute_bmr_tdee, compute_target_calories


@pytest.mark.unit
def test_build_day_plan_given_90_days_will_align_weight_and_balance() -> None:
    start = date(2026, 1, 1)
    end = date(2026, 3, 31)
    plans = build_day_plan(start, end, CUT_SCENARIO)

    assert len(plans) == 90
    assert plans[0].weight_kg == CUT_SCENARIO.start_weight_kg
    assert plans[-1].weight_kg == CUT_SCENARIO.end_weight_kg

    total_balance = sum(p.planned_balance_kcal for p in plans)
    weight_loss_kg = plans[0].weight_kg - plans[-1].weight_kg
    assert weight_loss_kg == pytest.approx(2.5, abs=0.01)
    assert -total_balance / KCAL_PER_KG_FAT == pytest.approx(-weight_loss_kg, abs=0.05)

    for plan in plans:
        assert plan.planned_consumed_kcal == pytest.approx(
            plan.target_kcal + plan.planned_balance_kcal,
            abs=0.02,
        )


@pytest.mark.unit
def test_compute_tdee_given_male_moderate_will_match_service_formula() -> None:
    bmr, tdee = compute_bmr_tdee(
        weight_kg=75.0,
        height_cm=175.0,
        age=30,
        gender="M",
        activity_level="moderate",
    )
    target = compute_target_calories(tdee=tdee, calorie_offset=-400, bmr=bmr)

    assert bmr == pytest.approx(1698.75, abs=0.1)
    assert tdee == pytest.approx(2633.06, abs=0.1)
    assert target == pytest.approx(2233.06, abs=0.1)
