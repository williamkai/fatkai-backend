from fastapi import APIRouter, Depends

from app.api.dependencies import CurrentUser, GetEnergyBalanceInsightsUseCaseDep
from app.api.v1.docs import insights_doc
from app.shared.base_schema import ResponseSchema
from app.use_cases.insights.schemas import EnergyBalanceInsightsParams, EnergyBalanceInsightsResponse

router = APIRouter()


@router.get(
    "/energy-balance",
    response_model=ResponseSchema[EnergyBalanceInsightsResponse],
    summary=insights_doc.ENERGY_BALANCE_SUMMARY,
    description=insights_doc.ENERGY_BALANCE_DESC,
    responses=insights_doc.ENERGY_BALANCE_RESPONSES,
)
async def get_energy_balance_insights(
    use_case: GetEnergyBalanceInsightsUseCaseDep,
    current_user: CurrentUser,
    params: EnergyBalanceInsightsParams = Depends(),
) -> ResponseSchema[EnergyBalanceInsightsResponse]:
    result = await use_case.execute(user_id=current_user.user_id, params=params)
    return ResponseSchema[EnergyBalanceInsightsResponse](data=result)
