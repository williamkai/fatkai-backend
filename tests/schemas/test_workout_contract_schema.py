from decimal import Decimal

import pytest

from app.features.fitness.schemas.workout_schema import WorkoutSetCreate, WorkoutSetDetail


@pytest.mark.unit
def test_workout_set_openapi_will_expose_set_order_only_on_read_schema() -> None:
    write_properties = WorkoutSetCreate.model_json_schema()["properties"]
    read_properties = WorkoutSetDetail.model_json_schema()["properties"]

    assert "set_order" not in write_properties
    assert "set_order" in read_properties


@pytest.mark.unit
@pytest.mark.parametrize(
    ("rpe", "expected_suffix"),
    ((None, "10kg x 5"), (Decimal("0.0"), "10kg x 5 @RPE 0.0"), (Decimal("1.0"), "10kg x 5 @RPE 1.0")),
)
def test_workout_set_display_given_optional_rpe_will_preserve_zero(
    rpe: Decimal | None,
    expected_suffix: str,
) -> None:
    detail = WorkoutSetDetail(set_order=1, weight=Decimal("10.00"), reps=5, rpe=rpe)

    assert detail.display_text == expected_suffix
