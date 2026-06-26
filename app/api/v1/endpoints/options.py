from fastapi import APIRouter

from app.api.dependencies import CurrentUser, GetAppOptionsUseCaseDep
from app.api.v1.docs import options_doc
from app.features.finance.schemas.options_schema import FinanceOptionsRead, build_finance_options
from app.shared.base_schema import ResponseSchema
from app.use_cases.options.schemas import AppOptionsRead

router = APIRouter()

# --- 全域選項 ---


@router.get(
    "/",
    response_model=ResponseSchema[AppOptionsRead],
    summary=options_doc.ALL_OPTIONS_SUMMARY,
    description=options_doc.ALL_OPTIONS_DESC,
    responses=options_doc.BASE_RESPONSES,
)
async def get_all_options(
    use_case: GetAppOptionsUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[AppOptionsRead]:
    result = use_case.execute()
    return ResponseSchema[AppOptionsRead](data=result)


# --- 記帳選項 ---


@router.get(
    "/finance",
    response_model=ResponseSchema[FinanceOptionsRead],
    summary=options_doc.FINANCE_OPTIONS_SUMMARY,
    description=options_doc.FINANCE_OPTIONS_DESC,
    responses=options_doc.BASE_RESPONSES,
)
async def get_finance_options(
    current_user: CurrentUser,
) -> ResponseSchema[FinanceOptionsRead]:
    return ResponseSchema[FinanceOptionsRead](data=build_finance_options())
