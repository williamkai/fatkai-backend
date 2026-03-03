# app/api/dependencies/repos.py
from collections.abc import Callable

from app.api.dependencies.core import DBSessionDep
from app.repositories import (
    DietLogRepository,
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
get_file_resource_repo =get_repo(FileResourceRepository)
get_note_repo = get_repo(NoteRepository)

# # 定義 Repo 依賴別名 (內部使用，或者極少數情況 API 需要直接讀 DB 時用)
# def get_user_repo(db: DBSessionDep) -> UserRepository:
#     return UserRepository(db)
#
# def get_role_repo(db: DBSessionDep) -> UserRoleRepository:
#     return UserRoleRepository(db)
#
# def get_food_item_repo(db: DBSessionDep) -> FoodItemRepository:
#     return FoodItemRepository(db)
#
# def get_user_module_access_repo(db: DBSessionDep)->UserModuleAccessRepository:
#     return UserModuleAccessRepository(db)
#
# def get_system_module_repo(db: DBSessionDep)->SystemModuleRepository:
#     return SystemModuleRepository(db)
#
# def get_diet_log_repo(db: DBSessionDep) -> DietLogRepository:
#     return DietLogRepository(db)
#
# def get_exercise_repo(db: DBSessionDep) -> ExerciseRepository:
#     return ExerciseRepository(db)
#
# def get_workout_session_repo(db: DBSessionDep) -> WorkoutSessionRepository:
#     return WorkoutSessionRepository(db)
#
# def get_workout_set_repo(db: DBSessionDep) -> WorkoutSetRepository:
#     return WorkoutSetRepository(db)
