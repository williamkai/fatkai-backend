# app/api/dependencies/services.py
from typing import Annotated

from fastapi import Depends

from app.features.auth.services import (
    AuthService,
    EmailVerificationService,
    ResendEmailSender,
    TokenService,
)
from app.features.auth.services.turnstile_service import TurnstileService
from app.features.file.services import FileService
from app.features.fitness.services import ExerciseService, WorkoutService
from app.features.health.services import BodyMetricService
from app.features.note.services import NoteService
from app.features.nutrition.services import DietLogService, FoodItemService
from app.features.user.services import AdminService, UserService

from .core import DBSessionDep, RedisDep
from .repos import (
    BodyMetricRepoDep,
    DietLogRepoDep,
    ExerciseRepoDep,
    FileResourceRepoDep,
    FoodItemRepoDep,
    NoteRepoDep,
    RoleRepoDep,
    SystemModuleRepoDep,
    UserModuleAccessRepoDep,
    UserProfileRepoDep,
    UserRepoDep,
    WorkoutSessionRepoDep,
    WorkoutSetRepoDep,
)

__all__ = [
    # 基礎設施
    "TokenServiceDep",
    "EmailSenderDep",
    "TurnstileServiceDep",
    # 系統與會員
    "AuthServiceDep",
    "UserServiceDep",
    "AdminServiceDep",
    "EmailVerificationServiceDep",
    # 飲食紀錄
    "FoodItemServiceDep",
    "DietLogServiceDep",
    # 健身訓練
    "ExerciseServiceDep",
    "WorkoutServiceDep",
    # 體態紀錄
    "BodyMetricServiceDep",
    # 檔案與筆記
    "FileServiceDep",
    "NoteServiceDep",
]

# ==========================================
#  基礎設施 (Infrastructure & Core)
# ==========================================

TokenServiceDep = Annotated[TokenService, Depends(TokenService)]
EmailSenderDep = Annotated[ResendEmailSender, Depends(ResendEmailSender)]
TurnstileServiceDep = Annotated[TurnstileService, Depends(TurnstileService)]


# ==========================================
#  系統與會員 (User, Auth & Admin)
# ==========================================


def get_auth_service(
    session: DBSessionDep,
    user_repo: UserRepoDep,
    token_service: TokenServiceDep,
    redis: RedisDep,
) -> AuthService:
    return AuthService(session=session, user_repo=user_repo, token_service=token_service, redis=redis)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_user_service(  # noqa
    session: DBSessionDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
    user_profile_repo: UserProfileRepoDep,
    system_module_repo: SystemModuleRepoDep,
    user_module_access_repo: UserModuleAccessRepoDep,
) -> UserService:
    return UserService(
        session=session,
        user_repo=user_repo,
        role_repo=role_repo,
        user_profile_repo=user_profile_repo,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
    )


UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_admin_service(
    session: DBSessionDep,
    system_module_repo: SystemModuleRepoDep,
    user_module_access_repo: UserModuleAccessRepoDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
) -> AdminService:
    return AdminService(
        session=session,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
        user_repo=user_repo,
        role_repo=role_repo,
    )


AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]


def get_email_verification_service(
    session: DBSessionDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
    redis: RedisDep,
    email_sender: EmailSenderDep,
) -> EmailVerificationService:
    return EmailVerificationService(
        session=session,
        user_repo=user_repo,
        role_repo=role_repo,
        redis=redis,
        email_sender=email_sender,
    )


EmailVerificationServiceDep = Annotated[EmailVerificationService, Depends(get_email_verification_service)]


# ==========================================
#  飲食紀錄 (Diet & Food)
# ==========================================


def get_food_item_service(
    session: DBSessionDep,
    food_item_repo: FoodItemRepoDep,
    user_repo: UserRepoDep,
) -> FoodItemService:
    return FoodItemService(session=session, food_item_repo=food_item_repo, user_repo=user_repo)


FoodItemServiceDep = Annotated[FoodItemService, Depends(get_food_item_service)]


def get_diet_log_service(
    session: DBSessionDep,
    diet_log_repo: DietLogRepoDep,
    food_item_repo: FoodItemRepoDep,
    user_repo: UserRepoDep,
) -> DietLogService:
    return DietLogService(
        session=session,
        diet_log_repo=diet_log_repo,
        food_item_repo=food_item_repo,
        user_repo=user_repo,
    )


DietLogServiceDep = Annotated[DietLogService, Depends(get_diet_log_service)]


# ==========================================
#  健身訓練 (Exercise & Workout)
# ==========================================


def get_exercise_service(
    session: DBSessionDep,
    exercise_repo: ExerciseRepoDep,
    user_repo: UserRepoDep,
) -> ExerciseService:
    return ExerciseService(session=session, exercise_repo=exercise_repo, user_repo=user_repo)


ExerciseServiceDep = Annotated[ExerciseService, Depends(get_exercise_service)]


def get_workout_service(
    session: DBSessionDep,
    workout_session_repo: WorkoutSessionRepoDep,
    workout_set_repo: WorkoutSetRepoDep,
    exercise_repo: ExerciseRepoDep,
    user_repo: UserRepoDep,
) -> WorkoutService:
    return WorkoutService(
        session=session,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
        user_repo=user_repo,
    )


WorkoutServiceDep = Annotated[WorkoutService, Depends(get_workout_service)]


# ==========================================
#  體態紀錄 (Body Metric)
# ==========================================


def get_body_metric_service(
    session: DBSessionDep,
    body_metric_repo: BodyMetricRepoDep,
    user_repo: UserRepoDep,
) -> BodyMetricService:
    return BodyMetricService(session=session, body_metric_repo=body_metric_repo, user_repo=user_repo)


BodyMetricServiceDep = Annotated[BodyMetricService, Depends(get_body_metric_service)]


# ==========================================
#  檔案與筆記 (File & Note)
# ==========================================


def get_file_service(
    session: DBSessionDep,
    file_resource_repo: FileResourceRepoDep,
    user_repo: UserRepoDep,
) -> FileService:
    return FileService(session=session, file_resource_repo=file_resource_repo, user_repo=user_repo)


FileServiceDep = Annotated[FileService, Depends(get_file_service)]


def get_note_service(
    session: DBSessionDep,
    note_repo: NoteRepoDep,
    user_repo: UserRepoDep,
    file_service: FileServiceDep,
) -> NoteService:
    return NoteService(session=session, note_repo=note_repo, user_repo=user_repo, file_service=file_service)


NoteServiceDep = Annotated[NoteService, Depends(get_note_service)]
