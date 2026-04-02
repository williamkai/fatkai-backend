# app/api/dependencies/__init__.py

from .auth import CurrentSuperUser, CurrentUser, TokenDep
from .core import DBSessionDep, RedisDep
from .services import (
    AdminServiceDep,
    AuthServiceDep,
    BodyMetricServiceDep,
    DietLogServiceDep,
    EmailSenderDep,
    EmailVerificationServiceDep,
    ExerciseServiceDep,
    FileServiceDep,
    FoodItemServiceDep,
    NoteServiceDep,
    TokenServiceDep,
    UserServiceDep,
    WorkoutServiceDep,
)
from .use_cases import GetDailyDashboardUseCaseDep

__all__ = [
    # 基礎
    "TokenServiceDep",
    "EmailSenderDep",
    # Auth
    "CurrentSuperUser",
    "CurrentUser",
    "TokenDep",
    # Core
    "DBSessionDep",
    "RedisDep",
    # Services
    "AdminServiceDep",
    "AuthServiceDep",
    "BodyMetricServiceDep",
    "DietLogServiceDep",
    "EmailVerificationServiceDep",
    "ExerciseServiceDep",
    "FileServiceDep",
    "FoodItemServiceDep",
    "NoteServiceDep",
    "TokenServiceDep",
    "UserServiceDep",
    "WorkoutServiceDep",
    # UseCase
    "GetDailyDashboardUseCaseDep",
]
