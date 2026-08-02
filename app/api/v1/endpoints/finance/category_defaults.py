from fastapi import APIRouter

from app.api.dependencies import CurrentUser, FinanceCategoryServiceDep
from app.api.v1.docs.finance import categories as finance_doc
from app.features.finance.schemas.category_schema import CategoryRead
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/",
    response_model=ResponseSchema[list[CategoryRead]],
    summary=finance_doc.CATEGORY_DEFAULTS_SUMMARY,
    description=finance_doc.CATEGORY_DEFAULTS_DESC,
    responses=finance_doc.CATEGORY_DEFAULTS_RESPONSES,
)
async def list_category_defaults(
    service: FinanceCategoryServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[list[CategoryRead]]:
    result = await service.list_system_categories()
    return ResponseSchema[list[CategoryRead]](data=result)
