from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.features.fitness.constants import WORKOUT_NOTE_MAX_LENGTH
from app.features.fitness.schemas.workout_schema import (
    WorkoutSearchParams,
    WorkoutSessionCreate,
    WorkoutSessionUpdate,
    WorkoutSetCreate,
    WorkoutSetDetail,
    WorkoutSetRead,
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


@pytest.mark.unit
@pytest.mark.parametrize(("rpe", "accepted"), (("0", False), ("1", True), ("10", True), ("10.1", False)))
def test_workout_set_create_given_rpe_boundary_will_accept_only_one_to_ten(rpe: str, accepted: bool) -> None:
    """L-047：RPE 寫入限 1–10，0 與超過 10 回驗證錯誤。"""
    payload = {"exercise_id": 1, "reps": 5, "rpe": rpe}
    if accepted:
        assert WorkoutSetCreate.model_validate(payload).rpe == Decimal(rpe)
    else:
        with pytest.raises(ValidationError):
            WorkoutSetCreate.model_validate(payload)


@pytest.mark.unit
def test_workout_set_read_given_legacy_zero_rpe_will_still_serialize() -> None:
    """L-047：收緊寫入前存下的 RPE 0 仍可讀回，不因讀取驗證失敗而 500。"""
    read = WorkoutSetRead.model_validate(
        {"id": 1, "session_id": 1, "set_order": 1, "exercise_id": 1, "reps": 5, "rpe": Decimal("0.0")}
    )
    assert read.rpe == Decimal("0.0")


@pytest.mark.unit
def test_workout_search_given_keyword_over_limit_will_reject() -> None:
    """L-008：Workout keyword 最多 200 字元，避免任意長度字串進入 ILIKE 與 count。"""
    with pytest.raises(ValidationError):
        WorkoutSearchParams.model_validate({"keyword": "x" * 201})
    assert WorkoutSearchParams.model_validate({"keyword": "x" * 200}).keyword == "x" * 200
