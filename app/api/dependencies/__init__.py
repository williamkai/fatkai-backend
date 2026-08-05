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

from .guards import (
    AccessTokenCookie,
    AccessTokenCookieDocDep,
    CurrentSuperUser,
    CurrentUser,
    DietLogBatchRateLimitDep,
    FinanceBudgetWriteRateLimitDep,
    GoogleOAuthCallbackRateLimitDep,
    GoogleOAuthLoginRateLimitDep,
    LoginRateLimitDep,
    PublicNoteReadRateLimitDep,
    RefreshCookieDep,
    RegisterRateLimitDep,
    ResendVerificationRateLimitDep,
    TokenDep,
    VerifyEmailRateLimitDep,
    WorkoutWriteRateLimitDep,
    get_current_superuser,
    require_module,
)
from .providers import (
    AdminFileUseCaseDep,
    AdminPermissionChangeUseCaseDep,
    AdminServiceDep,
    AuthServiceDep,
    BodyMetricServiceDep,
    BodyMetricUseCaseDep,
    CloseFinanceAccountUseCaseDep,
    DBSessionDep,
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
    GetAppOptionsUseCaseDep,
    GetDailyDashboardUseCaseDep,
    GetEnergyBalanceInsightsUseCaseDep,
    GetFinanceDashboardUseCaseDep,
    GetFinanceReportUseCaseDep,
    GetSyncStatusUseCaseDep,
    GetWorkoutDashboardUseCaseDep,
    GetWorkoutFilterMetadataUseCaseDep,
    GoogleOAuthServiceDep,
    ManagePublicExerciseImageUseCaseDep,
    ManagePublicFoodItemImageUseCaseDep,
    NoteServiceDep,
    PartitionFinanceAccountUseCaseDep,
    PublicNoteUseCaseDep,
    RedisDep,
    SocialLoginUseCaseDep,
    TokenServiceDep,
    TurnstileServiceDep,
    UserServiceDep,
    VerifyEmailUseCaseDep,
    WorkoutServiceDep,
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
    "AccessTokenCookieDocDep",
    "RefreshCookieDep",
    "get_current_superuser",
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
    "FinanceBudgetWriteRateLimitDep",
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
    "CloseFinanceAccountUseCaseDep",
    "PartitionFinanceAccountUseCaseDep",
    "GetFinanceDashboardUseCaseDep",
    "GetFinanceReportUseCaseDep",
    "GetSyncStatusUseCaseDep",
]
