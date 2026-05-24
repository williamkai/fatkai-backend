from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, require_module
from app.api.dependencies.providers.use_cases import GetFinanceDashboardUseCaseDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.dashboard_schema import FinanceDashboard
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_finance_module = [Depends(require_module(ModuleCode.FINANCE))]


@router.get(
    "/",
    response_model=ResponseSchema[FinanceDashboard],
    summary=finance_doc.DASHBOARD_SUMMARY,
    description=finance_doc.DASHBOARD_DESC,
    responses=finance_doc.REPORT_RESPONSES,
    dependencies=_finance_module,
)
async def get_finance_dashboard(
    use_case: GetFinanceDashboardUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[FinanceDashboard]:
    result = await use_case.execute(user_id=current_user.user_id)
    return ResponseSchema[FinanceDashboard](data=result)
