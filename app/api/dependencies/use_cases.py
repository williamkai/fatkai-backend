from typing import Annotated

from fastapi import Depends

from app.use_cases import GetDailyDashboardUseCase, GetWorkoutDashboardUseCase, GetWorkoutFilterMetadataUseCase
from app.use_cases.health import BodyMetricUseCase

from .repos import (
    BodyMetricRepoDep,
    DietLogRepoDep,
    UserRepoDep,
    WorkoutSessionRepoDep,
)
from .services import BodyMetricServiceDep

__all__ = [
    "GetDailyDashboardUseCaseDep",
    "GetWorkoutFilterMetadataUseCaseDep",
    "GetWorkoutDashboardUseCaseDep",
    "BodyMetricUseCaseDep",
]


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
