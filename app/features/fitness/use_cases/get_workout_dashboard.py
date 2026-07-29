from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import TypedDict

from app.features.fitness.repositories import WorkoutDashboardRow, WorkoutSessionRepository
from app.features.fitness.schemas.workout_schema import (
    DailyExerciseRecord,
    ExerciseProgressSummary,
    PartProgressSummary,
    WorkoutAggregationParams,
    WorkoutDashboardResponse,
    WorkoutSetDetail,
)
from app.shared.numeric import decimal_round


class _ExerciseGroup(TypedDict):
    name: str
    dates: defaultdict[date, list[WorkoutSetDetail]]


_GroupedData = defaultdict[str, defaultdict[int, _ExerciseGroup]]
_DASHBOARD_DECIMAL_PLACES = 2


class GetWorkoutDashboardUseCase:
    def __init__(self, workout_session_repo: WorkoutSessionRepository) -> None:
        self.workout_session_repo = workout_session_repo

    async def execute(self, user_id: int, params: WorkoutAggregationParams) -> WorkoutDashboardResponse:
        rows = await self.workout_session_repo.get_dashboard_flat_data(
            user_id=user_id,
            start_date=params.start_date,
            end_date=params.end_date,
            session_titles=params.session_titles,
            exercise_parts=params.exercise_parts,
            exercise_ids=params.exercise_ids,
            min_weight_thresholds=params.min_weight_thresholds,
        )
        grouped = self._group_rows(rows)
        parts_progress = self._build_parts_progress(grouped)
        return WorkoutDashboardResponse(
            start_date=params.start_date,
            end_date=params.end_date,
            parts_progress=parts_progress,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _group_rows(rows: list[WorkoutDashboardRow]) -> _GroupedData:
        """將扁平 DB rows 按 (部位 → 動作 → 日期) 分組"""
        grouped: _GroupedData = defaultdict(lambda: defaultdict(lambda: {"name": "", "dates": defaultdict(list)}))
        for row in rows:
            part = row.exercise_part or "其他"
            ex_id = row.exercise_id
            grouped[part][ex_id]["name"] = row.exercise_name
            grouped[part][ex_id]["dates"][row.record_date].append(
                WorkoutSetDetail(
                    set_id=row.set_id,
                    session_id=row.session_id,
                    session_start_time=row.session_start_time,
                    set_order=row.set_order,
                    weight=row.weight,
                    reps=row.reps,
                    rpe=row.rpe,
                )
            )
        return grouped

    @staticmethod
    def _build_parts_progress(grouped: _GroupedData) -> list[PartProgressSummary]:
        """將分組資料轉換為含統計數字的 Pydantic Schema"""
        parts_progress: list[PartProgressSummary] = []

        for part_name, exercises_dict in grouped.items():
            exercise_summaries: list[ExerciseProgressSummary] = []

            for ex_id, ex_data in exercises_dict.items():
                daily_records: list[DailyExerciseRecord] = []

                for rec_date, sets in ex_data["dates"].items():
                    sets.sort(
                        key=lambda item: (
                            item.session_start_time,
                            item.session_id,
                            item.set_order,
                            item.set_id,
                        )
                    )
                    max_weight = max(s.weight for s in sets)
                    total_volume = sum((s.weight * s.reps for s in sets), Decimal("0"))
                    avg_weight = sum((s.weight for s in sets), Decimal("0")) / Decimal(len(sets))

                    daily_records.append(
                        DailyExerciseRecord(
                            record_date=rec_date,
                            max_weight=decimal_round(max_weight, _DASHBOARD_DECIMAL_PLACES),
                            total_volume=decimal_round(total_volume, _DASHBOARD_DECIMAL_PLACES),
                            avg_weight=decimal_round(avg_weight, _DASHBOARD_DECIMAL_PLACES),
                            total_sets=len(sets),
                            sets=sets,
                        )
                    )

                daily_records.sort(key=lambda x: x.record_date)
                exercise_summaries.append(
                    ExerciseProgressSummary(
                        exercise_id=ex_id,
                        exercise_name=ex_data["name"],
                        daily_records=daily_records,
                    )
                )

            parts_progress.append(PartProgressSummary(part_name=part_name, exercises=exercise_summaries))

        return parts_progress
