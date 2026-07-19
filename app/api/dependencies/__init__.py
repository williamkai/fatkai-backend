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

from .guards.auth import AccessTokenCookie, CurrentSuperUser, CurrentUser, TokenDep, get_current_superuser
from .guards.permissions import require_module
from .guards.rate_limit import (
    DietLogBatchRateLimitDep,
    GoogleOAuthCallbackRateLimitDep,
    GoogleOAuthLoginRateLimitDep,
    LoginRateLimitDep,
    PublicNoteReadRateLimitDep,
    RegisterRateLimitDep,
    ResendVerificationRateLimitDep,
    VerifyEmailRateLimitDep,
    WorkoutWriteRateLimitDep,
)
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
    FinanceAccountServiceDep,
    FinanceBudgetServiceDep,
    FinanceCategoryServiceDep,
    FinanceGoalServiceDep,
    FinanceTransactionServiceDep,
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
    AdminFileUseCaseDep,
    AdminPermissionChangeUseCaseDep,
    BodyMetricUseCaseDep,
    CloseFinanceAccountUseCaseDep,
    GetAppOptionsUseCaseDep,
    GetDailyDashboardUseCaseDep,
    GetEnergyBalanceInsightsUseCaseDep,
    GetFinanceDashboardUseCaseDep,
    GetFinanceReportUseCaseDep,
    GetWorkoutDashboardUseCaseDep,
    GetWorkoutFilterMetadataUseCaseDep,
    ManagePublicExerciseImageUseCaseDep,
    ManagePublicFoodItemImageUseCaseDep,
    PartitionFinanceAccountUseCaseDep,
    PublicNoteUseCaseDep,
    SocialLoginUseCaseDep,
    VerifyEmailUseCaseDep,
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
    "AccessTokenCookie",
    "get_current_superuser",
    "ResendEmailSender",
    # Core
    "DBSessionDep",
    "RedisDep",
    # Rate Limit
    "LoginRateLimitDep",
    "RegisterRateLimitDep",
    "ResendVerificationRateLimitDep",
    "VerifyEmailRateLimitDep",
    "GoogleOAuthLoginRateLimitDep",
    "GoogleOAuthCallbackRateLimitDep",
    "DietLogBatchRateLimitDep",
    "WorkoutWriteRateLimitDep",
    "PublicNoteReadRateLimitDep",
    # Permissions
    "require_module",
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
    # Finance Services
    "FinanceAccountServiceDep",
    "FinanceCategoryServiceDep",
    "FinanceTransactionServiceDep",
    "FinanceBudgetServiceDep",
    "FinanceGoalServiceDep",
    # UseCase
    "AdminFileUseCaseDep",
    "AdminPermissionChangeUseCaseDep",
    "BodyMetricUseCaseDep",
    "GetAppOptionsUseCaseDep",
    "GetDailyDashboardUseCaseDep",
    "GetEnergyBalanceInsightsUseCaseDep",
    "GetWorkoutFilterMetadataUseCaseDep",
    "GetWorkoutDashboardUseCaseDep",
    "ManagePublicFoodItemImageUseCaseDep",
    "ManagePublicExerciseImageUseCaseDep",
    "PublicNoteUseCaseDep",
    "SocialLoginUseCaseDep",
    "VerifyEmailUseCaseDep",
    # Finance UseCase
    "CloseFinanceAccountUseCaseDep",
    "PartitionFinanceAccountUseCaseDep",
    "GetFinanceDashboardUseCaseDep",
    "GetFinanceReportUseCaseDep",
]
