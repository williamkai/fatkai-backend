"""學員帳號消失時，教練仍不可讀取健康資料。"""

from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import NotFoundError
from app.features.coaching.repositories import CoachingRelationshipRepository
from app.features.fitness.repositories import WorkoutSessionRepository
from app.features.fitness.schemas.workout_schema import WorkoutSearchParams
from app.features.user.repositories import UserRepository
from app.use_cases.coaching.trainee_workout_logs import TraineeWorkoutLogUseCase
from tests.utility.factory import build_coaching_relationship

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.mark.parametrize("operation", ("list", "detail"))
async def test_trainee_log_given_missing_eligibility_will_reject_before_reading_logs(operation: str) -> None:
    relationships = AsyncMock(spec=CoachingRelationshipRepository)
    relationships.get_active_for_coach.return_value = build_coaching_relationship(coach_user_id=1, trainee_user_id=2)
    users = AsyncMock(spec=UserRepository)
    users.get_module_eligibility.return_value = None
    workouts = AsyncMock(spec=WorkoutSessionRepository)
    use_case = TraineeWorkoutLogUseCase(relationships, workouts, users)

    with pytest.raises(NotFoundError, match="找不到指導關係"):
        if operation == "list":
            await use_case.list_logs(1, 3, WorkoutSearchParams())
        else:
            await use_case.get_log(1, 3, 4)

    workouts.search_user_sessions.assert_not_awaited()
    workouts.get_session_with_details.assert_not_awaited()
