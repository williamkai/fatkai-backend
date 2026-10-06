from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, TraineeWorkoutLogUseCaseDep, require_module
from app.api.v1.docs.coaching import trainee_workout_logs as logs_doc
from app.features.fitness.schemas.workout_schema import WorkoutSearchParams
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode
from app.use_cases.coaching.schemas import TraineeWorkoutSessionRead

# 教練端：需 FITNESS_COACHING 與 WORKOUT_LOG；掛載於 /coaching/relationships，學員 id 只從關係取得
router = APIRouter(
    dependencies=[Depends(require_module(ModuleCode.FITNESS_COACHING, ModuleCode.WORKOUT_LOG))],
)


@router.get(
    "/{relationship_id}/workout-logs",
    response_model=PageResponseSchema[TraineeWorkoutSessionRead],
    summary=logs_doc.LIST_SUMMARY,
    description=logs_doc.LIST_DESC,
    responses=logs_doc.LIST_RESPONSES,
)
async def list_trainee_workout_logs(
    relationship_id: int,
    use_case: TraineeWorkoutLogUseCaseDep,
    current_user: CurrentUser,
    params: WorkoutSearchParams = Depends(),
) -> PageResponseSchema[TraineeWorkoutSessionRead]:
    result = await use_case.list_logs(current_user.user_id, relationship_id, params)
    return PageResponseSchema[TraineeWorkoutSessionRead](data=result)


@router.get(
    "/{relationship_id}/workout-logs/{session_id}",
    response_model=ResponseSchema[TraineeWorkoutSessionRead],
    summary=logs_doc.GET_SUMMARY,
    description=logs_doc.GET_DESC,
    responses=logs_doc.GET_RESPONSES,
)
async def get_trainee_workout_log(
    relationship_id: int,
    session_id: int,
    use_case: TraineeWorkoutLogUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[TraineeWorkoutSessionRead]:
    result = await use_case.get_log(current_user.user_id, relationship_id, session_id)
    return ResponseSchema[TraineeWorkoutSessionRead](data=result)
