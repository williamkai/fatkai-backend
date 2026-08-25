"""LifeGoalUpdate schema 驗證單元測試（M-08：清空 target_quantity 時連帶清空其餘量化欄位）。"""

from datetime import date

import pytest
from pydantic import ValidationError

from app.features.life_calculator.schemas.life_goal_schema import LifeGoalUpdate
from app.shared.constants import LifeGoalStatus


@pytest.mark.unit
def test_life_goal_update_given_target_quantity_explicit_null_will_clear_other_quantity_fields() -> None:
    """PATCH 只送 target_quantity=null 時，current_quantity/quantity_unit/quantity_step 應一併清空。"""
    update = LifeGoalUpdate(
        person_id=1,
        title="學會彈鋼琴",
        target_date=date(2027, 1, 1),
        status=LifeGoalStatus.IN_PROGRESS,
        note="進度紀錄",
        target_quantity=None,
        current_quantity=50,
        quantity_unit="公里",
        quantity_step=5,
    )

    assert update.target_quantity is None
    assert update.current_quantity is None
    assert update.quantity_unit is None
    assert update.quantity_step is None
    assert update.model_dump(exclude_unset=True)["target_quantity"] is None
    assert update.model_dump(exclude_unset=True)["current_quantity"] is None
    assert update.model_dump(exclude_unset=True)["quantity_unit"] is None
    assert update.model_dump(exclude_unset=True)["quantity_step"] is None


@pytest.mark.unit
def test_life_goal_update_given_target_quantity_absent_will_not_touch_other_quantity_fields() -> None:
    """PATCH 未帶 target_quantity 時，不應動到其餘量化欄位（維持 exclude_unset 語意）。"""
    # 以 **dict 建構，刻意不帶 target_quantity/quantity_unit/quantity_step，測的就是這三個欄位缺席時的行為。
    update = LifeGoalUpdate(
        **{
            "person_id": 1,
            "title": "學會彈鋼琴",
            "target_date": date(2027, 1, 1),
            "status": LifeGoalStatus.IN_PROGRESS,
            "note": "進度紀錄",
            "current_quantity": 50,
        }
    )

    assert "target_quantity" not in update.model_fields_set
    assert update.current_quantity == 50
    assert update.model_dump(exclude_unset=True)["current_quantity"] == 50
    assert "target_quantity" not in update.model_dump(exclude_unset=True)


@pytest.mark.unit
def test_life_goal_update_given_title_explicit_null_will_raise_validation_error() -> None:
    """既有規則不受影響：title 不可明確設為 null。"""
    with pytest.raises(ValidationError):
        LifeGoalUpdate(
            person_id=1,
            title=None,
            target_date=date(2027, 1, 1),
            status=LifeGoalStatus.IN_PROGRESS,
            note="進度紀錄",
            target_quantity=None,
            current_quantity=None,
            quantity_unit=None,
            quantity_step=None,
        )
