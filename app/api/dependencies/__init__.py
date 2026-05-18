# app/api/dependencies/__init__.py

from .auth import CurrentSuperUser, CurrentUser, TokenDep
from .core import DBSessionDep, RedisDep
from .rate_limit import LoginRateLimitDep, RegisterRateLimitDep, ResendVerificationRateLimitDep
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
    GoogleOAuthServiceDep,
    NoteServiceDep,
    TokenServiceDep,
    TurnstileServiceDep,
    UserServiceDep,
    WorkoutServiceDep,
)
from .use_cases import (
    BodyMetricUseCaseDep,
    GetDailyDashboardUseCaseDep,
    GetEnergyBalanceInsightsUseCaseDep,
    GetWorkoutDashboardUseCaseDep,
    GetWorkoutFilterMetadataUseCaseDep,
    SocialLoginUseCaseDep,
)

__all__ = [
    # 基礎
    "TokenServiceDep",
    "EmailSenderDep",
    "TurnstileServiceDep",
    "GoogleOAuthServiceDep",
    # Auth
    "CurrentSuperUser",
    "CurrentUser",
    "TokenDep",
    # Core
    "DBSessionDep",
    "RedisDep",
    # Rate Limit
    "LoginRateLimitDep",
    "RegisterRateLimitDep",
    "ResendVerificationRateLimitDep",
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
    "BodyMetricUseCaseDep",
    "GetDailyDashboardUseCaseDep",
    "GetEnergyBalanceInsightsUseCaseDep",
    "GetWorkoutFilterMetadataUseCaseDep",
    "GetWorkoutDashboardUseCaseDep",
    "SocialLoginUseCaseDep",
]
