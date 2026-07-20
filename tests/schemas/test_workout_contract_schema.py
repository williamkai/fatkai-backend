from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.features.fitness.constants import WORKOUT_NOTE_MAX_LENGTH
from app.features.fitness.schemas.workout_schema import (
    WorkoutSessionCreate,
    WorkoutSessionUpdate,
    WorkoutSetCreate,
    WorkoutSetDetail,
)


@pytest.mark.unit
def test_workout_dashboard_set_detail_schema_will_expose_stable_identity_fields() -> None:
    write_properties = WorkoutSetCreate.model_json_schema()["properties"]
    read_properties = WorkoutSetDetail.model_json_schema()["properties"]

    assert "set_order" not in write_properties
    assert {
        "set_id",
        "session_id",
        "session_start_time",
        "set_order",
    } <= read_properties.keys()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("rpe", "expected_suffix"),
    ((None, "10kg x 5"), (Decimal("0.0"), "10kg x 5 @RPE 0.0"), (Decimal("1.0"), "10kg x 5 @RPE 1.0")),
)
def test_workout_set_display_given_optional_rpe_will_preserve_zero(
    rpe: Decimal | None,
    expected_suffix: str,
) -> None:
    detail = WorkoutSetDetail(
        set_id=100,
        session_id=10,
        session_start_time=datetime(2026, 1, 1, 8, tzinfo=UTC),
        set_order=1,
        weight=Decimal("10.00"),
        reps=5,
        rpe=rpe,
    )
    assert detail.display_text == expected_suffix


@pytest.mark.unit
def test_workout_note_given_max_length_will_accept_create_and_update() -> None:
    note = "訓" * WORKOUT_NOTE_MAX_LENGTH

    created = WorkoutSessionCreate.model_validate(
        {
            "start_time": datetime(2026, 1, 1, 8, tzinfo=UTC),
            "note": note,
        }
    )
    updated = WorkoutSessionUpdate.model_validate(
        {
            "note": note,
        }
    )

    assert created.note == note
    assert updated.note == note


@pytest.mark.unit
def test_workout_create_given_note_over_max_length_will_raise_validation_error() -> None:
    note = "訓" * (WORKOUT_NOTE_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        WorkoutSessionCreate.model_validate(
            {
                "start_time": datetime(2026, 1, 1, 8, tzinfo=UTC),
                "note": note,
            }
        )


@pytest.mark.unit
def test_workout_update_given_note_over_max_length_will_raise_validation_error() -> None:
    note = "訓" * (WORKOUT_NOTE_MAX_LENGTH + 1)

    with pytest.raises(ValidationError):
        WorkoutSessionUpdate.model_validate(
            {
                "note": note,
            }
        )
