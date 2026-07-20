# tests/use_cases/workout/test_get_workout_dashboard.py
"""GetWorkoutDashboardUseCase 單元測試（Repository 以 AsyncMock，驗證分組與統計邏輯）。"""

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.features.fitness.repositories import WorkoutDashboardRow, WorkoutSessionRepository
from app.features.fitness.schemas.workout_schema import WorkoutAggregationParams
from app.features.fitness.use_cases.get_workout_dashboard import GetWorkoutDashboardUseCase


def _params(start: str = "2026-01-01", end: str = "2026-01-31") -> WorkoutAggregationParams:
    return WorkoutAggregationParams(start_date=date.fromisoformat(start), end_date=date.fromisoformat(end))


def _row(
    *,
    exercise_id: int = 1,
    exercise_name: str = "深蹲",
    exercise_part: str | None = "腿",
    record_date: date = date(2026, 1, 10),
    session_id: int = 10,
    session_start_time: datetime = datetime(2026, 1, 10, 1, tzinfo=UTC),
    set_id: int = 100,
    set_order: int = 1,
    weight: Decimal = Decimal("100.00"),
    reps: int = 5,
    rpe: Decimal | None = None,
) -> WorkoutDashboardRow:
    return WorkoutDashboardRow(
        exercise_id=exercise_id,
        exercise_name=exercise_name,
        exercise_part=exercise_part,
        record_date=record_date,
        session_id=session_id,
        session_start_time=session_start_time,
        set_id=set_id,
        set_order=set_order,
        weight=weight,
        reps=reps,
        rpe=rpe,
    )


def _svc(rows: list) -> GetWorkoutDashboardUseCase:
    repo = AsyncMock(spec=WorkoutSessionRepository)
    repo.get_dashboard_flat_data = AsyncMock(return_value=rows)
    return GetWorkoutDashboardUseCase(repo)


# =====================================================================
# execute
# =====================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_empty_rows_will_return_empty_parts() -> None:
    """execute：無資料時 parts_progress 應為空 list。"""
    svc = _svc([])
    result = await svc.execute(user_id=1, params=_params())
    assert result.parts_progress == []
    assert result.start_date == date(2026, 1, 1)
    assert result.end_date == date(2026, 1, 31)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_decimal_weight_threshold_will_forward_without_float_conversion() -> None:
    repo = AsyncMock(spec=WorkoutSessionRepository)
    repo.get_dashboard_flat_data = AsyncMock(return_value=[])
    svc = GetWorkoutDashboardUseCase(repo)
    params = WorkoutAggregationParams.model_validate(
        {
            "start_date": "2026-01-01",
            "end_date": "2026-01-31",
            "min_weight_thresholds": {"1": "22.55"},
        }
    )

    await svc.execute(user_id=1, params=params)

    assert repo.get_dashboard_flat_data.await_args.kwargs["min_weight_thresholds"] == {1: Decimal("22.55")}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_single_row_will_build_correct_structure() -> None:
    """execute：單筆資料應正確對應到 part → exercise → daily_record → set。"""
    svc = _svc([_row(weight=Decimal("80.0"), reps=10)])
    result = await svc.execute(user_id=1, params=_params())

    assert len(result.parts_progress) == 1
    part = result.parts_progress[0]
    assert part.part_name == "腿"

    assert len(part.exercises) == 1
    ex = part.exercises[0]
    assert ex.exercise_id == 1
    assert ex.exercise_name == "深蹲"

    assert len(ex.daily_records) == 1
    rec = ex.daily_records[0]
    assert rec.total_sets == 1
    assert rec.max_weight == 80.0
    assert rec.total_volume == 800.0  # 80 * 10
    assert rec.avg_weight == 80.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_multiple_sets_on_same_day_will_aggregate_stats() -> None:
    """execute：同一天同一動作多組，應正確計算最大重量、總訓練量、平均重量。"""
    rows = [
        _row(set_order=1, weight=Decimal("100.0"), reps=5),
        _row(set_order=2, weight=Decimal("80.0"), reps=8),
        _row(set_order=3, weight=Decimal("60.0"), reps=12),
    ]
    svc = _svc(rows)
    result = await svc.execute(user_id=1, params=_params())

    rec = result.parts_progress[0].exercises[0].daily_records[0]
    assert rec.total_sets == 3
    assert rec.max_weight == 100.0
    assert rec.total_volume == round(100 * 5 + 80 * 8 + 60 * 12, 1)  # 1860.0
    assert rec.avg_weight == round((100 + 80 + 60) / 3, 1)


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rows", "expected_max", "expected_volume", "expected_average"),
    (
        ([_row(weight=Decimal("0.04"), reps=1)], Decimal("0.04"), Decimal("0.04"), Decimal("0.04")),
        (
            [_row(weight=Decimal("22.55"), reps=1), _row(weight=Decimal("1.00"), reps=1, set_order=2)],
            Decimal("22.55"),
            Decimal("23.55"),
            Decimal("11.78"),
        ),
        (
            [
                _row(weight=Decimal("1.00"), reps=1),
                _row(weight=Decimal("2.00"), reps=1, set_order=2),
                _row(weight=Decimal("2.00"), reps=1, set_order=3),
            ],
            Decimal("2.00"),
            Decimal("5.00"),
            Decimal("1.67"),
        ),
    ),
)
async def test_execute_given_two_decimal_weights_will_preserve_aggregate_precision(
    rows: list[WorkoutDashboardRow],
    expected_max: Decimal,
    expected_volume: Decimal,
    expected_average: Decimal,
) -> None:
    result = await _svc(rows).execute(user_id=1, params=_params())

    record = result.parts_progress[0].exercises[0].daily_records[0]
    assert record.max_weight == expected_max
    assert record.total_volume == expected_volume
    assert record.avg_weight == expected_average


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_null_part_will_group_as_other() -> None:
    """execute：exercise_part 為 None 的動作應歸入「其他」分組。"""
    svc = _svc([_row(exercise_part=None)])
    result = await svc.execute(user_id=1, params=_params())
    assert result.parts_progress[0].part_name == "其他"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_multiple_dates_will_sort_daily_records() -> None:
    """execute：同一動作跨多天，daily_records 應按日期升冪排序。"""
    rows = [
        _row(record_date=date(2026, 1, 20), set_order=1, weight=Decimal("90.0"), reps=5),
        _row(record_date=date(2026, 1, 5), set_order=1, weight=Decimal("70.0"), reps=8),
    ]
    svc = _svc(rows)
    result = await svc.execute(user_id=1, params=_params())

    records = result.parts_progress[0].exercises[0].daily_records
    assert len(records) == 2
    assert records[0].record_date == date(2026, 1, 5)
    assert records[1].record_date == date(2026, 1, 20)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_multiple_parts_and_exercises() -> None:
    """execute：多個部位、多個動作應正確分組，不互相干擾。"""
    rows = [
        _row(exercise_id=1, exercise_name="深蹲", exercise_part="腿", weight=Decimal("100.0"), reps=5),
        _row(exercise_id=2, exercise_name="臥推", exercise_part="胸", weight=Decimal("80.0"), reps=8),
        _row(exercise_id=1, exercise_name="深蹲", exercise_part="腿", weight=Decimal("90.0"), reps=6, set_order=2),
    ]
    svc = _svc(rows)
    result = await svc.execute(user_id=1, params=_params())

    parts_map = {p.part_name: p for p in result.parts_progress}
    assert "腿" in parts_map
    assert "胸" in parts_map

    leg_rec = parts_map["腿"].exercises[0].daily_records[0]
    assert leg_rec.total_sets == 2
    assert leg_rec.max_weight == 100.0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_same_day_multiple_sessions_will_flatten_with_stable_session_order() -> None:
    morning = datetime(2026, 1, 10, 1, tzinfo=UTC)
    evening = datetime(2026, 1, 10, 10, tzinfo=UTC)

    rows = [
        # 刻意亂序，確認Use Case不依賴Repository輸入順序
        _row(
            session_id=20,
            session_start_time=evening,
            set_id=202,
            set_order=2,
            weight=Decimal("82"),
        ),
        _row(
            session_id=10,
            session_start_time=morning,
            set_id=102,
            set_order=2,
            weight=Decimal("72"),
        ),
        _row(
            session_id=20,
            session_start_time=evening,
            set_id=201,
            set_order=1,
            weight=Decimal("80"),
        ),
        _row(
            session_id=10,
            session_start_time=morning,
            set_id=101,
            set_order=1,
            weight=Decimal("70"),
        ),
    ]

    result = await _svc(rows).execute(
        user_id=1,
        params=_params(),
    )

    record = result.parts_progress[0].exercises[0].daily_records[0]

    assert record.total_sets == 4
    assert [
        (
            item.session_id,
            item.session_start_time,
            item.set_order,
            item.set_id,
        )
        for item in record.sets
    ] == [
        (10, morning, 1, 101),
        (10, morning, 2, 102),
        (20, evening, 1, 201),
        (20, evening, 2, 202),
    ]
