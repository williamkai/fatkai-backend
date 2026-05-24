"""記帳報表 API：/v1/finance/reports。

薄封裝 GetFinanceReportUseCase：/monthly 分類占比、/trend 多月收支趨勢。
"""

from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, require_module
from app.api.dependencies.providers.use_cases import GetFinanceReportUseCaseDep
from app.api.v1.docs import finance_doc
from app.features.finance.schemas.report_schema import MonthlyReport, ReportQueryParams, TrendQueryParams, TrendReport
from app.shared.base_schema import ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()
_finance_module = [Depends(require_module(ModuleCode.FINANCE))]


@router.get(
    "/monthly",
    response_model=ResponseSchema[MonthlyReport],
    summary=finance_doc.MONTHLY_REPORT_SUMMARY,
    description=finance_doc.MONTHLY_REPORT_DESC,
    responses=finance_doc.REPORT_RESPONSES,
    dependencies=_finance_module,
)
async def get_monthly_report(
    use_case: GetFinanceReportUseCaseDep,
    current_user: CurrentUser,
    params: ReportQueryParams = Depends(),
) -> ResponseSchema[MonthlyReport]:
    result = await use_case.get_monthly_report(
        user_id=current_user.user_id,
        year=params.year,
        month=params.month,
    )
    return ResponseSchema[MonthlyReport](data=result)


@router.get(
    "/trend",
    response_model=ResponseSchema[TrendReport],
    summary=finance_doc.TREND_REPORT_SUMMARY,
    description=finance_doc.TREND_REPORT_DESC,
    responses=finance_doc.REPORT_RESPONSES,
    dependencies=_finance_module,
)
async def get_trend_report(
    use_case: GetFinanceReportUseCaseDep,
    current_user: CurrentUser,
    params: TrendQueryParams = Depends(),
) -> ResponseSchema[TrendReport]:
    result = await use_case.get_trend_report(user_id=current_user.user_id, months=params.months)
    return ResponseSchema[TrendReport](data=result)
