from typing import Annotated

from fastapi import Depends

from app.use_cases import GetDailyDashboardUseCase

from .repos import (
    BodyMetricRepoDep,
    DietLogRepoDep,
    UserRepoDep,
)

__all__ = ["GetDailyDashboardUseCaseDep"]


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
