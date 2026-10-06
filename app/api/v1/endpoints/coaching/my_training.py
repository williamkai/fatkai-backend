from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, GetMyTrainingUseCaseDep, GetWorkoutDraftUseCaseDep, require_module
from app.api.v1.docs.coaching import my_training as my_training_doc
from app.features.coaching.constants import WEEKDAY_MAX, WEEKDAY_MIN
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode
from app.shared.date_range import SupportedDate
from app.use_cases.coaching.schemas import MyTrainingRead, WorkoutDraftRead

# 學員端：登入並持有 WORKOUT_LOG 即可，不要求任何教練模組，也不查教練資格（ADR-0011）
router = APIRouter(dependencies=[Depends(require_module(ModuleCode.WORKOUT_LOG))])


@router.get(
    "",
    response_model=ResponseSchema[MyTrainingRead],
    summary=my_training_doc.LIST_SUMMARY,
    description=my_training_doc.LIST_DESC,
    responses=my_training_doc.LIST_RESPONSES,
)
async def get_my_training(
    use_case: GetMyTrainingUseCaseDep,
    current_user: CurrentUser,
    target_date: Annotated[
        SupportedDate | None, Query(alias="date", description="查某一天（臺北曆日），預設今天")
    ] = None,
    week_of: Annotated[SupportedDate | None, Query(description="查該日期所在的週（週一到週日），與 date 擇一")] = None,
) -> ResponseSchema[MyTrainingRead]:
    result = await use_case.execute(current_user.user_id, target_date, week_of)
    return ResponseSchema[MyTrainingRead](data=result)


@router.get(
    "/workout-draft",
    response_model=ResponseSchema[WorkoutDraftRead],
    summary=my_training_doc.DRAFT_SUMMARY,
    description=my_training_doc.DRAFT_DESC,
    responses=my_training_doc.DRAFT_RESPONSES,
)
async def get_workout_draft(
    use_case: GetWorkoutDraftUseCaseDep,
    current_user: CurrentUser,
    relationship_id: Annotated[int, Query(ge=1, description="要帶入哪位教練的課表（指導關係 ID）")],
    target_date: Annotated[SupportedDate | None, Query(alias="date", description="依哪一天解析，預設今天")] = None,
    program_weekday: Annotated[
        int | None,
        Query(ge=WEEKDAY_MIN, le=WEEKDAY_MAX, description="直接取週期計畫的某個星期（ISO，週一=1），忽略特別安排"),
    ] = None,
) -> ResponseSchema[WorkoutDraftRead]:
    result = await use_case.execute(current_user.user_id, relationship_id, target_date, program_weekday)
    return ResponseSchema[WorkoutDraftRead](data=result)
