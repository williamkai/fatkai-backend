"""LifeCalculatorPersonUpdate schema 驗證單元測試（L-09：改用共用 reject_explicit_null_fields 後的行為回歸）。"""

from datetime import date, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from app.features.life_calculator.schemas.life_calculator_person_schema import (
    LifeCalculatorPersonCreate,
    LifeCalculatorPersonUpdate,
)
from app.shared.constants import Gender
from app.utils.date_utils import today_tpe


@pytest.mark.unit
def test_life_calculator_person_update_given_relation_label_explicit_null_will_raise_validation_error() -> None:
    """relation_label 為必填欄位，PATCH 明確傳 null 應 422。"""
    with pytest.raises(ValidationError):
        LifeCalculatorPersonUpdate(relation_label=None, birthday=date(2000, 1, 1), gender=Gender.MALE, expected_age=80)


@pytest.mark.unit
def test_life_calculator_person_update_given_birthday_explicit_null_will_raise_validation_error() -> None:
    """birthday 為必填欄位，PATCH 明確傳 null 應 422。"""
    with pytest.raises(ValidationError):
        LifeCalculatorPersonUpdate(relation_label="媽媽", birthday=None, gender=Gender.FEMALE, expected_age=85)


@pytest.mark.unit
def test_life_calculator_person_update_given_expected_age_explicit_null_will_succeed() -> None:
    """expected_age 非必填欄位，PATCH 明確傳 null 應允許（清除手動覆寫值）。"""
    update = LifeCalculatorPersonUpdate(
        relation_label="爸爸", birthday=date(1970, 5, 1), gender=Gender.MALE, expected_age=None
    )

    assert update.expected_age is None
    assert update.model_dump(exclude_unset=True) == {
        "relation_label": "爸爸",
        "birthday": date(1970, 5, 1),
        "gender": Gender.MALE,
        "expected_age": None,
    }


@pytest.mark.unit
def test_life_calculator_person_create_given_future_birthday_will_raise_validation_error() -> None:
    """L-11：生日不可晚於台北曆日今日（與 UserProfileUpdate 同規則）。"""
    with pytest.raises(ValidationError):
        LifeCalculatorPersonCreate(
            relation_label="未來人", birthday=today_tpe() + timedelta(days=1), gender=None, expected_age=None
        )


@pytest.mark.unit
def test_life_calculator_person_update_given_future_birthday_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        payload: dict[str, Any] = {"birthday": today_tpe() + timedelta(days=1)}
        LifeCalculatorPersonUpdate(**payload)


@pytest.mark.unit
def test_life_calculator_person_create_given_today_birthday_will_succeed() -> None:
    created = LifeCalculatorPersonCreate(relation_label="新生兒", birthday=today_tpe(), gender=None, expected_age=None)

    assert created.birthday == today_tpe()
