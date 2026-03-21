# app/api/dependencies/repos.py
from collections.abc import Callable

from app.api.dependencies.core import DBSessionDep
from app.repositories import (
    BodyMetricLogRepository,
    DietLogRepository,
    EmailVerificationTokenRepository,
    ExerciseRepository,
    FileResourceRepository,
    FoodItemRepository,
    NoteRepository,
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserProfileRepository,
    UserRepository,
    UserRoleRepository,
    WorkoutSessionRepository,
    WorkoutSetRepository,
)
from app.repositories.base import BaseRepository


def get_repo[T: BaseRepository](repo_class: type[T]) -> Callable[[DBSessionDep], T]:
    """泛型 Repo 依賴工廠"""

    def _get_repo(db: DBSessionDep) -> T:
        return repo_class(db)

    return _get_repo


get_user_repo = get_repo(UserRepository)
get_role_repo = get_repo(UserRoleRepository)
get_user_profile_repo = get_repo(UserProfileRepository)
get_food_item_repo = get_repo(FoodItemRepository)
get_user_module_access_repo = get_repo(UserModuleAccessRepository)
get_system_module_repo = get_repo(SystemModuleRepository)
get_diet_log_repo = get_repo(DietLogRepository)
get_exercise_repo = get_repo(ExerciseRepository)
get_workout_session_repo = get_repo(WorkoutSessionRepository)
get_workout_set_repo = get_repo(WorkoutSetRepository)
get_file_resource_repo = get_repo(FileResourceRepository)
get_note_repo = get_repo(NoteRepository)
get_body_metric_repo = get_repo(BodyMetricLogRepository)
get_email_verification_token_repo = get_repo(EmailVerificationTokenRepository)
