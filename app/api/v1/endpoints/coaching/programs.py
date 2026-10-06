from fastapi import APIRouter

from app.api.dependencies import (
    CurrentUser,
    TrainingContentQueryUseCaseDep,
    TrainingProgramServiceDep,
    TrainingProgramWriteUseCaseDep,
)
from app.api.v1.docs.coaching import programs as program_doc
from app.api.v1.endpoints.coaching._guards import COACH_GUARD, COACH_WRITE_GUARD
from app.features.coaching.schemas.training_schema import ProgramPatch, ProgramReplace
from app.shared.base_schema import ResponseSchema
from app.use_cases.coaching.schemas import ProgramRead

# 教練端週期計畫；掛載於 /coaching/relationships，授權由「有效關係的教練」決定，不接受用戶端傳入學員 id

router = APIRouter()


@router.put(
    "/{relationship_id}/program",
    response_model=ResponseSchema[ProgramRead],
    dependencies=[COACH_WRITE_GUARD],
    summary=program_doc.REPLACE_SUMMARY,
    description=program_doc.REPLACE_DESC,
    responses=program_doc.REPLACE_RESPONSES,
)
async def replace_program(
    relationship_id: int,
    data: ProgramReplace,
    use_case: TrainingProgramWriteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[ProgramRead]:
    result = await use_case.replace(current_user.user_id, relationship_id, data)
    return ResponseSchema[ProgramRead](data=result)


@router.get(
    "/{relationship_id}/program",
    response_model=ResponseSchema[ProgramRead],
    dependencies=[COACH_GUARD],
    summary=program_doc.GET_SUMMARY,
    description=program_doc.GET_DESC,
    responses=program_doc.GET_RESPONSES,
)
async def get_program(
    relationship_id: int,
    use_case: TrainingContentQueryUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[ProgramRead]:
    result = await use_case.get_program(current_user.user_id, relationship_id)
    return ResponseSchema[ProgramRead](data=result)


@router.patch(
    "/{relationship_id}/program",
    response_model=ResponseSchema[ProgramRead],
    dependencies=[COACH_WRITE_GUARD],
    summary=program_doc.PATCH_SUMMARY,
    description=program_doc.PATCH_DESC,
    responses=program_doc.PATCH_RESPONSES,
)
async def patch_program(
    relationship_id: int,
    data: ProgramPatch,
    use_case: TrainingProgramWriteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[ProgramRead]:
    result = await use_case.patch(current_user.user_id, relationship_id, data)
    return ResponseSchema[ProgramRead](data=result)


@router.delete(
    "/{relationship_id}/program",
    response_model=ResponseSchema[bool],
    dependencies=[COACH_GUARD],
    summary=program_doc.DELETE_SUMMARY,
    description=program_doc.DELETE_DESC,
    responses=program_doc.DELETE_RESPONSES,
)
async def delete_program(
    relationship_id: int,
    service: TrainingProgramServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete(current_user.user_id, relationship_id)
    return ResponseSchema[bool](data=result)
