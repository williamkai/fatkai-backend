from collections import defaultdict

from app.repositories import WorkoutSessionRepository
from app.schemas.workout_schema import (
    DailyExerciseRecord,
    ExerciseProgressSummary,
    PartProgressSummary,
    WorkoutAggregationParams,
    WorkoutDashboardResponse,
    WorkoutSetDetail,
)


class GetWorkoutDashboardUseCase:
    def __init__(self, workout_session_repo: WorkoutSessionRepository) -> None:
        self.workout_session_repo = workout_session_repo

    async def execute(self, user_id: int, params: WorkoutAggregationParams) -> WorkoutDashboardResponse:
        # 1. 將 Pydantic Schema 解構，傳入純 Python 參數給 Repository
        rows = await self.workout_session_repo.get_dashboard_flat_data(
            user_id=user_id,
            start_date=params.start_date,
            end_date=params.end_date,
            session_titles=params.session_titles,
            exercise_parts=params.exercise_parts,
            exercise_ids=params.exercise_ids,
            min_weight_thresholds=params.min_weight_thresholds,
        )

        # 2. 資料結構設計: dict[part_name][exercise_id] = {"name": str, "dates": dict[record_date][list_of_sets]}
        grouped_data: defaultdict[str, defaultdict[int, dict]] = defaultdict(
            lambda: defaultdict(lambda: {"name": "", "dates": defaultdict(list)})
        )

        # 3. 遍歷並分配扁平資料
        for row in rows:
            part_name = row.exercise_part or "其他"
            ex_id = row.exercise_id
            rec_date = row.record_date

            grouped_data[part_name][ex_id]["name"] = row.exercise_name

            set_detail = WorkoutSetDetail(
                set_order=row.set_order,
                weight=row.weight,
                reps=row.reps,
                rpe=row.rpe,
            )
            grouped_data[part_name][ex_id]["dates"][rec_date].append(set_detail)

        # 4. 轉換為 Pydantic Schema 並進行統計計算
        parts_progress: list[PartProgressSummary] = []

        for part_name, exercises_dict in grouped_data.items():
            exercise_summaries: list[ExerciseProgressSummary] = []

            for ex_id, ex_data in exercises_dict.items():
                daily_records: list[DailyExerciseRecord] = []

                for rec_date, sets in ex_data["dates"].items():
                    max_weight = max(s.weight for s in sets)
                    total_volume = sum(s.weight * s.reps for s in sets)
                    avg_weight = sum(s.weight for s in sets) / len(sets) if sets else 0.0

                    daily_records.append(
                        DailyExerciseRecord(
                            record_date=rec_date,
                            max_weight=round(max_weight, 1),
                            total_volume=round(total_volume, 1),
                            avg_weight=round(avg_weight, 1),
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

            parts_progress.append(
                PartProgressSummary(
                    part_name=part_name,
                    exercises=exercise_summaries,
                )
            )

        return WorkoutDashboardResponse(
            start_date=params.start_date,
            end_date=params.end_date,
            parts_progress=parts_progress,
        )
