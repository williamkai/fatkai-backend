from datetime import date

from app.features.fitness.repositories import WorkoutSessionRepository
from app.features.fitness.schemas.workout_schema import ExerciseOption, WorkoutFilterMetadataResponse


class GetWorkoutFilterMetadataUseCase:
    def __init__(self, workout_session_repo: WorkoutSessionRepository) -> None:
        self.workout_session_repo = workout_session_repo

    async def execute(self, user_id: int, start_date: date, end_date: date) -> WorkoutFilterMetadataResponse:
        """執行獲取訓練紀錄過濾器選項的業務邏輯"""
        rows = await self.workout_session_repo.get_filter_metadata(user_id, start_date, end_date)

        titles: set[str] = set()
        parts: set[str] = set()
        exercises_map: dict[int, ExerciseOption] = {}

        for row in rows:
            if row.title:
                titles.add(row.title)
            if row.exercise_part:
                parts.add(row.exercise_part)

            if row.exercise_id not in exercises_map:
                exercises_map[row.exercise_id] = ExerciseOption(
                    id=row.exercise_id,
                    name=row.exercise_name,
                    part=row.exercise_part,
                    exercise_type=row.exercise_type,
                )

        return WorkoutFilterMetadataResponse(
            session_titles=sorted(titles),
            exercise_parts=sorted(parts),
            exercises=sorted(exercises_map.values(), key=lambda x: x.id),
        )
