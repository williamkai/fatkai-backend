# app/api/dependencies/services.py
from typing import Annotated

from fastapi import Depends

# ==========================================
#  [1. 引入 Repo (型別與工廠)] - 按領域分組
# ==========================================
# --- 系統與會員 (User & Admin) ---
# --- 飲食紀錄 (Diet & Food) ---
# --- 健身訓練 (Fitness & Workout) ---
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

# ==========================================
#  [2. 引入 Service 類別] - 按領域分組
# ==========================================
# --- 系統與會員 (User & Admin) ---
# --- 飲食紀錄 (Diet & Food) ---
# --- 健身訓練 (Fitness & Workout) ---
from app.services import (
    AdminService,
    AuthService,
    BodyMetricService,
    DietLogService,
    EmailVerificationService,
    ExerciseService,
    FileService,
    FoodItemService,
    NoteService,
    ResendEmailSender,
    TokenService,
    UserService,
    WorkoutService,
)

from .core import DBSessionDep
from .repos import (
    get_body_metric_repo,
    get_diet_log_repo,
    get_email_verification_token_repo,
    get_exercise_repo,
    get_file_resource_repo,
    get_food_item_repo,
    get_note_repo,
    get_role_repo,
    get_system_module_repo,
    get_user_module_access_repo,
    get_user_profile_repo,
    get_user_repo,
    get_workout_session_repo,
    get_workout_set_repo,
)

# ==========================================
#  [3. 定義 Service 工廠 (DI 邏輯)] - 按領域分組
# ==========================================


# -----------------------------------
#  Domain: User & Admin
# -----------------------------------
def get_token_service() -> TokenService:
    return TokenService()


def get_email_sender() -> ResendEmailSender:
    return ResendEmailSender()


def get_auth_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    token_service: Annotated[TokenService, Depends(get_token_service)],
) -> AuthService:
    return AuthService(user_repo, token_service)


def get_user_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
    user_profile_repo: Annotated[UserProfileRepository, Depends(get_user_profile_repo)],
    system_module_repo: Annotated[SystemModuleRepository, Depends(get_system_module_repo)],
    user_module_access_repo: Annotated[UserModuleAccessRepository, Depends(get_user_module_access_repo)],
) -> UserService:
    return UserService(user_repo, role_repo, user_profile_repo, system_module_repo, user_module_access_repo)


def get_admin_service(
    system_module_repo: Annotated[SystemModuleRepository, Depends(get_system_module_repo)],
    user_module_access_repo: Annotated[UserModuleAccessRepository, Depends(get_user_module_access_repo)],
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
) -> AdminService:
    return AdminService(system_module_repo, user_module_access_repo, user_repo, role_repo)


def get_email_verification_service(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    role_repo: Annotated[UserRoleRepository, Depends(get_role_repo)],
    token_repo: Annotated[EmailVerificationTokenRepository, Depends(get_email_verification_token_repo)],
    email_sender: Annotated[ResendEmailSender, Depends(get_email_sender)],
) -> EmailVerificationService:
    return EmailVerificationService(
        user_repo=user_repo, role_repo=role_repo, token_repo=token_repo, email_sender=email_sender
    )


# -----------------------------------
#  Domain: Diet & Food
# -----------------------------------
def get_food_item_service(
    food_item_repo: Annotated[FoodItemRepository, Depends(get_food_item_repo)],
) -> FoodItemService:
    return FoodItemService(food_item_repo)


def get_diet_log_service(
    db: DBSessionDep,
    diet_log_repo: Annotated[DietLogRepository, Depends(get_diet_log_repo)],
    food_service: Annotated[FoodItemService, Depends(get_food_item_service)],
) -> DietLogService:
    return DietLogService(db, diet_log_repo, food_service)


# -----------------------------------
#  Domain: Fitness & Workout
# -----------------------------------
def get_exercise_service(exercise_repo: Annotated[ExerciseRepository, Depends(get_exercise_repo)]) -> ExerciseService:
    return ExerciseService(exercise_repo)


def get_workout_service(
    db: DBSessionDep,
    workout_session_repo: Annotated[WorkoutSessionRepository, Depends(get_workout_session_repo)],
    workout_set_repo: Annotated[WorkoutSetRepository, Depends(get_workout_set_repo)],
    exercise_service: Annotated[ExerciseService, Depends(get_exercise_service)],
) -> WorkoutService:
    return WorkoutService(db, workout_session_repo, workout_set_repo, exercise_service)


# -----------------------------------
#  Domain: Note & file
# -----------------------------------


def get_file_resource_service(
    file_resource_repo: Annotated[FileResourceRepository, Depends(get_file_resource_repo)],
) -> FileService:
    return FileService(file_resource_repo)


def get_note_service(
    note_repo: Annotated[NoteRepository, Depends(get_note_repo)],
    file_repo: Annotated[FileResourceRepository, Depends(get_file_resource_repo)],
) -> NoteService:
    return NoteService(note_repo, file_repo)


# -----------------------------------
#  Domain: BodyMetric
# -----------------------------------


def get_body_metric_service(
    metric_repo: Annotated[BodyMetricLogRepository, Depends(get_body_metric_repo)],
) -> BodyMetricService:
    return BodyMetricService(metric_repo)


# ==========================================
#  [4. 導出 Router 專用的別名 (Type Aliases)]
# ==========================================

# --- 系統與會員 ---
TokenServiceDep = Annotated[TokenService, Depends(get_token_service)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
UserServiceDep = Annotated[UserService, Depends(get_user_service)]
AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]
EmailVerificationServiceDep = Annotated[EmailVerificationService, Depends(get_email_verification_service)]

# --- 飲食紀錄 ---
FoodItemServiceDep = Annotated[FoodItemService, Depends(get_food_item_service)]
DietLogServiceDep = Annotated[DietLogService, Depends(get_diet_log_service)]

# --- 健身訓練 ---
ExerciseServiceDep = Annotated[ExerciseService, Depends(get_exercise_service)]
WorkoutServiceDep = Annotated[WorkoutService, Depends(get_workout_service)]

# --- 體態紀錄 ---
BodyMetricServiceDep = Annotated[BodyMetricService, Depends(get_body_metric_service)]

# --- 檔案處理 ---
FileServiceDep = Annotated[FileService, Depends(get_file_resource_service)]

# --- 筆記 ---
NoteServiceDep = Annotated[NoteService, Depends(get_note_service)]
