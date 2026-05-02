from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.features.file.repositories.file_resource_repo import FileResourceRepository
    from app.features.fitness.repositories.exercise_repo import ExerciseRepository
    from app.features.fitness.repositories.workout_session_repo import WorkoutSessionRepository
    from app.features.fitness.repositories.workout_set_repo import WorkoutSetRepository
    from app.features.health.repositories.body_metric_log_repo import BodyMetricLogRepository
    from app.features.note.repositories.note_repo import NoteRepository
    from app.features.nutrition.repositories.diet_log_repo import DietLogRepository
    from app.features.nutrition.repositories.food_item_repo import FoodItemRepository
    from app.features.user.repositories.system_module_repo import SystemModuleRepository
    from app.features.user.repositories.user_module_access_repo import UserModuleAccessRepository
    from app.features.user.repositories.user_profile_repo import UserProfileRepository
    from app.features.user.repositories.user_repo import UserRepository
    from app.features.user.repositories.user_role_repo import UserRoleRepository

_module_map: dict[str, tuple[str, str]] = {
    "BodyMetricLogRepository": ("app.features.health.repositories.body_metric_log_repo", "BodyMetricLogRepository"),
    "DietLogRepository": ("app.features.nutrition.repositories.diet_log_repo", "DietLogRepository"),
    "ExerciseRepository": ("app.features.fitness.repositories.exercise_repo", "ExerciseRepository"),
    "FileResourceRepository": ("app.features.file.repositories.file_resource_repo", "FileResourceRepository"),
    "FoodItemRepository": ("app.features.nutrition.repositories.food_item_repo", "FoodItemRepository"),
    "NoteRepository": ("app.features.note.repositories.note_repo", "NoteRepository"),
    "SystemModuleRepository": ("app.features.user.repositories.system_module_repo", "SystemModuleRepository"),
    "UserModuleAccessRepository": ("app.features.user.repositories.user_module_access_repo", "UserModuleAccessRepository"),
    "UserProfileRepository": ("app.features.user.repositories.user_profile_repo", "UserProfileRepository"),
    "UserRepository": ("app.features.user.repositories.user_repo", "UserRepository"),
    "UserRoleRepository": ("app.features.user.repositories.user_role_repo", "UserRoleRepository"),
    "WorkoutSessionRepository": ("app.features.fitness.repositories.workout_session_repo", "WorkoutSessionRepository"),
    "WorkoutSetRepository": ("app.features.fitness.repositories.workout_set_repo", "WorkoutSetRepository"),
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
