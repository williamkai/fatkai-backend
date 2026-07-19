# tests/use_cases/workout/test_get_filter_metadata.py
"""GetWorkoutFilterMetadataUseCase 單元測試（Repository 以 AsyncMock）。"""

from datetime import date
from unittest.mock import AsyncMock

import pytest

from app.features.fitness.repositories import WorkoutFilterMetadataRow, WorkoutSessionRepository
from app.features.fitness.use_cases.get_filter_metadata import GetWorkoutFilterMetadataUseCase


def _row(
    *,
    title: str | None = "晨練",
    exercise_id: int = 1,
    exercise_name: str = "深蹲",
    exercise_part: str | None = "腿",
    exercise_type: str | None = "槓鈴",
) -> WorkoutFilterMetadataRow:
    return WorkoutFilterMetadataRow(
        title=title,
        exercise_id=exercise_id,
        exercise_name=exercise_name,
        exercise_part=exercise_part,
        exercise_type=exercise_type,
    )


def _svc(rows: list) -> GetWorkoutFilterMetadataUseCase:
    repo = AsyncMock(spec=WorkoutSessionRepository)
    repo.get_filter_metadata = AsyncMock(return_value=rows)
    return GetWorkoutFilterMetadataUseCase(repo)


_DATE = date(2026, 1, 1)


# =====================================================================
# execute
# =====================================================================


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_empty_rows_will_return_empty_result() -> None:
    """execute：無資料時三個集合均為空 list。"""
    result = await _svc([]).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert result.session_titles == []
    assert result.exercise_parts == []
    assert result.exercises == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_rows_will_deduplicate_titles_and_parts() -> None:
    """execute：重複的 title / part 應去重。"""
    rows = [
        _row(title="晨練", exercise_id=1, exercise_part="腿"),
        _row(title="晨練", exercise_id=2, exercise_name="臥推", exercise_part="胸"),
    ]
    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert result.session_titles == ["晨練"]  # 去重且只有一個
    assert sorted(result.exercise_parts) == ["胸", "腿"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_rows_will_sort_titles_and_parts() -> None:
    """execute：session_titles 與 exercise_parts 應按字典序升冪排序。"""
    rows = [
        _row(title="晚練", exercise_part="胸"),
        _row(title="晨練", exercise_part="腿"),
    ]
    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert result.session_titles == ["晚練", "晨練"]
    assert result.exercise_parts == ["胸", "腿"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_null_title_will_be_excluded() -> None:
    """execute：title 為 None 的 row 不應出現在 session_titles。"""
    rows = [_row(title=None)]
    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert result.session_titles == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_null_part_will_be_excluded() -> None:
    """execute：exercise_part 為 None 時不加入 exercise_parts。"""
    rows = [_row(exercise_part=None)]
    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert result.exercise_parts == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_duplicate_exercise_id_will_deduplicate() -> None:
    """execute：相同 exercise_id 出現多次只應保留一個 ExerciseOption。"""
    rows = [
        _row(exercise_id=1, exercise_name="深蹲"),
        _row(exercise_id=1, exercise_name="深蹲"),  # 重複
    ]
    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert len(result.exercises) == 1
    assert result.exercises[0].id == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_multiple_exercises_will_sort_by_id() -> None:
    """execute：exercises 應按 exercise_id 升冪排序。"""
    rows = [
        _row(exercise_id=3, exercise_name="硬舉"),
        _row(exercise_id=1, exercise_name="深蹲"),
        _row(exercise_id=2, exercise_name="臥推"),
    ]
    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)
    assert [ex.id for ex in result.exercises] == [1, 2, 3]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_exercise_type_will_return_value_in_metadata() -> None:
    rows = [_row(exercise_type="啞鈴"), _row(exercise_id=2, exercise_name="徒手蹲", exercise_type=None)]

    result = await _svc(rows).execute(user_id=1, start_date=_DATE, end_date=_DATE)

    assert [(item.id, item.exercise_type) for item in result.exercises] == [(1, "啞鈴"), (2, None)]
