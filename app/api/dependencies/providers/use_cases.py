from typing import Annotated

from fastapi import Depends

from app.features.auth.use_cases import SocialLoginUseCase
from app.features.fitness.use_cases import GetWorkoutDashboardUseCase, GetWorkoutFilterMetadataUseCase
from app.use_cases import GetAppOptionsUseCase, GetDailyDashboardUseCase, GetEnergyBalanceInsightsUseCase
from app.use_cases.health import BodyMetricUseCase

from .core import DBSessionDep
from .repos import (
    BodyMetricRepoDep,
    DietLogRepoDep,
    RoleRepoDep,
    SystemModuleRepoDep,
    UserModuleAccessRepoDep,
    UserRepoDep,
    UserSocialAccountRepoDep,
    WorkoutSessionRepoDep,
)
from .services import AuthServiceDep, BodyMetricServiceDep, GoogleOAuthServiceDep

__all__ = [
    "GetAppOptionsUseCaseDep",
    "GetDailyDashboardUseCaseDep",
    "GetEnergyBalanceInsightsUseCaseDep",
    "GetWorkoutFilterMetadataUseCaseDep",
    "GetWorkoutDashboardUseCaseDep",
    "BodyMetricUseCaseDep",
    "SocialLoginUseCaseDep",
]


def get_app_options_use_case() -> GetAppOptionsUseCase:
    return GetAppOptionsUseCase()


GetAppOptionsUseCaseDep = Annotated[GetAppOptionsUseCase, Depends(get_app_options_use_case)]


def get_daily_dashboard_use_case(
    diet_log_repo: DietLogRepoDep,
    body_metric_repo: BodyMetricRepoDep,
    user_repo: UserRepoDep,
) -> GetDailyDashboardUseCase:
    return GetDailyDashboardUseCase(
        diet_log_repo=diet_log_repo,
        body_metric_repo=body_metric_repo,
        user_repo=user_repo,
    )


GetDailyDashboardUseCaseDep = Annotated[GetDailyDashboardUseCase, Depends(get_daily_dashboard_use_case)]


def get_energy_balance_insights_use_case(
    user_repo: UserRepoDep,
    diet_log_repo: DietLogRepoDep,
    body_metric_repo: BodyMetricRepoDep,
) -> GetEnergyBalanceInsightsUseCase:
    return GetEnergyBalanceInsightsUseCase(
        user_repo=user_repo,
        diet_log_repo=diet_log_repo,
        body_metric_repo=body_metric_repo,
    )


GetEnergyBalanceInsightsUseCaseDep = Annotated[
    GetEnergyBalanceInsightsUseCase, Depends(get_energy_balance_insights_use_case)
]


def get_workout_filter_metadata_use_case(
    workout_session_repo: WorkoutSessionRepoDep,
) -> GetWorkoutFilterMetadataUseCase:
    return GetWorkoutFilterMetadataUseCase(
        workout_session_repo=workout_session_repo,
    )


GetWorkoutFilterMetadataUseCaseDep = Annotated[
    GetWorkoutFilterMetadataUseCase, Depends(get_workout_filter_metadata_use_case)
]


def get_workout_dashboard_use_case(
    workout_session_repo: WorkoutSessionRepoDep,
) -> GetWorkoutDashboardUseCase:
    return GetWorkoutDashboardUseCase(
        workout_session_repo=workout_session_repo,
    )


GetWorkoutDashboardUseCaseDep = Annotated[GetWorkoutDashboardUseCase, Depends(get_workout_dashboard_use_case)]


def get_body_metric_use_case(
    user_repo: UserRepoDep,
    body_metric_service: BodyMetricServiceDep,
) -> BodyMetricUseCase:
    return BodyMetricUseCase(user_repo=user_repo, body_metric_service=body_metric_service)


BodyMetricUseCaseDep = Annotated[BodyMetricUseCase, Depends(get_body_metric_use_case)]


def get_social_login_use_case(  # noqa
    session: DBSessionDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
    social_repo: UserSocialAccountRepoDep,
    system_module_repo: SystemModuleRepoDep,
    user_module_access_repo: UserModuleAccessRepoDep,
    auth_service: AuthServiceDep,
    google_service: GoogleOAuthServiceDep,
) -> SocialLoginUseCase:
    return SocialLoginUseCase(
        session=session,
        user_repo=user_repo,
        role_repo=role_repo,
        social_repo=social_repo,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
        auth_service=auth_service,
        google_service=google_service,
    )


SocialLoginUseCaseDep = Annotated[SocialLoginUseCase, Depends(get_social_login_use_case)]
