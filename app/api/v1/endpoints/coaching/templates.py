from fastapi import APIRouter, Depends

from app.api.dependencies import (
    CurrentUser,
    TrainingContentQueryUseCaseDep,
    TrainingTemplateServiceDep,
    TrainingTemplateWriteUseCaseDep,
)
from app.api.v1.docs.coaching import templates as template_doc
from app.api.v1.endpoints.coaching._guards import COACH_GUARD, COACH_WRITE_GUARD
from app.features.coaching.schemas.training_schema import (
    TemplateCreate,
    TemplateListParams,
    TemplateSummaryRead,
    TemplateUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.use_cases.coaching.schemas import TemplateRead

# 教練端模板庫；守衛逐路由宣告（寫入需 FITNESS_COACHING + EXERCISE_LIB，讀取與刪除只需 FITNESS_COACHING）

router = APIRouter()


@router.post(
    "",
    response_model=ResponseSchema[TemplateRead],
    dependencies=[COACH_WRITE_GUARD],
    summary=template_doc.CREATE_SUMMARY,
    description=template_doc.CREATE_DESC,
    responses=template_doc.CREATE_RESPONSES,
)
async def create_template(
    data: TemplateCreate,
    use_case: TrainingTemplateWriteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[TemplateRead]:
    result = await use_case.create(current_user.user_id, data)
    return ResponseSchema[TemplateRead](data=result)


@router.get(
    "",
    response_model=PageResponseSchema[TemplateSummaryRead],
    dependencies=[COACH_GUARD],
    summary=template_doc.LIST_SUMMARY,
    description=template_doc.LIST_DESC,
    responses=template_doc.LIST_RESPONSES,
)
async def list_templates(
    service: TrainingTemplateServiceDep,
    current_user: CurrentUser,
    params: TemplateListParams = Depends(),
) -> PageResponseSchema[TemplateSummaryRead]:
    result = await service.list_templates(current_user.user_id, params)
    return PageResponseSchema[TemplateSummaryRead](data=result)


@router.get(
    "/{template_id}",
    response_model=ResponseSchema[TemplateRead],
    dependencies=[COACH_GUARD],
    summary=template_doc.GET_SUMMARY,
    description=template_doc.GET_DESC,
    responses=template_doc.GET_RESPONSES,
)
async def get_template(
    template_id: int,
    use_case: TrainingContentQueryUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[TemplateRead]:
    result = await use_case.get_template(current_user.user_id, template_id)
    return ResponseSchema[TemplateRead](data=result)


@router.patch(
    "/{template_id}",
    response_model=ResponseSchema[TemplateRead],
    dependencies=[COACH_WRITE_GUARD],
    summary=template_doc.UPDATE_SUMMARY,
    description=template_doc.UPDATE_DESC,
    responses=template_doc.UPDATE_RESPONSES,
)
async def update_template(
    template_id: int,
    data: TemplateUpdate,
    use_case: TrainingTemplateWriteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[TemplateRead]:
    result = await use_case.update(current_user.user_id, template_id, data)
    return ResponseSchema[TemplateRead](data=result)


@router.delete(
    "/{template_id}",
    response_model=ResponseSchema[bool],
    dependencies=[COACH_GUARD],
    summary=template_doc.DELETE_SUMMARY,
    description=template_doc.DELETE_DESC,
    responses=template_doc.DELETE_RESPONSES,
)
async def delete_template(
    template_id: int,
    service: TrainingTemplateServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete(current_user.user_id, template_id)
    return ResponseSchema[bool](data=result)
