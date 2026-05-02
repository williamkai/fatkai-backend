from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.health.repository import BodyMetricLogRepository
    from app.nutrition.repositories.diet_log_repo import DietLogRepository
    from app.fitness.repositories.exercise_repo import ExerciseRepository
    from app.files.repository import FileResourceRepository
    from app.nutrition.repositories.food_item_repo import FoodItemRepository
    from app.notes.repository import NoteRepository
    from app.user.repositories.system_module_repo import SystemModuleRepository
    from app.user.repositories.user_module_access_repo import UserModuleAccessRepository
    from app.user.repositories.user_profile_repo import UserProfileRepository
    from app.user.repositories.user_repo import UserRepository
    from app.user.repositories.user_role_repo import UserRoleRepository
    from app.fitness.repositories.workout_session_repo import WorkoutSessionRepository
    from app.fitness.repositories.workout_set_repo import WorkoutSetRepository

_module_map: dict[str, tuple[str, str]] = {
    "BodyMetricLogRepository": ("app.health.repository", "BodyMetricLogRepository"),
    "DietLogRepository": ("app.nutrition.repositories.diet_log_repo", "DietLogRepository"),
    "ExerciseRepository": ("app.fitness.repositories.exercise_repo", "ExerciseRepository"),
    "FileResourceRepository": ("app.files.repository", "FileResourceRepository"),
    "FoodItemRepository": ("app.nutrition.repositories.food_item_repo", "FoodItemRepository"),
    "NoteRepository": ("app.notes.repository", "NoteRepository"),
    "SystemModuleRepository": ("app.user.repositories.system_module_repo", "SystemModuleRepository"),
    "UserModuleAccessRepository": ("app.user.repositories.user_module_access_repo", "UserModuleAccessRepository"),
    "UserProfileRepository": ("app.user.repositories.user_profile_repo", "UserProfileRepository"),
    "UserRepository": ("app.user.repositories.user_repo", "UserRepository"),
    "UserRoleRepository": ("app.user.repositories.user_role_repo", "UserRoleRepository"),
    "WorkoutSessionRepository": ("app.fitness.repositories.workout_session_repo", "WorkoutSessionRepository"),
    "WorkoutSetRepository": ("app.fitness.repositories.workout_set_repo", "WorkoutSetRepository"),
}


def __getattr__(name: str) -> object:
    if name in _module_map:
        import importlib
        module_path, attr = _module_map[name]
        module = importlib.import_module(module_path)
        value = getattr(module, attr)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_module_map.keys())
