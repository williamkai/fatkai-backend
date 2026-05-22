"""
FastAPI 依賴注入統一入口。

分層：
- providers/：DI 組裝（DB、Repo、Service、UseCase 實例）
- guards/：守衛／攔截（認證、模組權限、Rate Limit）

規則：
- providers 不得 import guards
- guards 可 import providers
- Endpoint / Test 優先從本 package 匯入，避免散落子路徑
"""

from .guards.auth import CurrentSuperUser, CurrentUser, OAuth2DualBearer, TokenDep, get_current_superuser
from .guards.permissions import require_admin, require_module
from .guards.rate_limit import LoginRateLimitDep, RegisterRateLimitDep, ResendVerificationRateLimitDep
from .providers.core import DBSessionDep, RedisDep
from .providers.services import (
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
    ResendEmailSender,
    TokenServiceDep,
    TurnstileServiceDep,
    UserServiceDep,
    WorkoutServiceDep,
)
from .providers.use_cases import (
    BodyMetricUseCaseDep,
    GetAppOptionsUseCaseDep,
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
    "OAuth2DualBearer",
    "get_current_superuser",
    "ResendEmailSender",
    # Core
    "DBSessionDep",
    "RedisDep",
    # Rate Limit
    "LoginRateLimitDep",
    "RegisterRateLimitDep",
    "ResendVerificationRateLimitDep",
    # Permissions
    "require_module",
    "require_admin",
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
    "UserServiceDep",
    "WorkoutServiceDep",
    # UseCase
    "BodyMetricUseCaseDep",
    "GetAppOptionsUseCaseDep",
    "GetDailyDashboardUseCaseDep",
    "GetEnergyBalanceInsightsUseCaseDep",
    "GetWorkoutFilterMetadataUseCaseDep",
    "GetWorkoutDashboardUseCaseDep",
    "SocialLoginUseCaseDep",
]
