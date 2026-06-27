from fastapi import APIRouter

from app.api.dependencies import CurrentUser, GetAppOptionsUseCaseDep
from app.api.v1.docs import options_doc
from app.features.finance.schemas.options_schema import FinanceOptionsRead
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
# 補充：現在是這樣處理，因為GetAppOptionsUseCase 已經把所有選項都回傳了，所以直接回傳 finance 選項即可
# 但這種方式如果在很多參數會有效能問題，因為現在只有一個所以無感，如果以後很多才要考慮在拆分
# 所以維持現在這樣，不然在這邊就考慮要跟第三方登入那種方式感覺超級過度開發


@router.get(
    "/finance",
    response_model=ResponseSchema[FinanceOptionsRead],
    summary=options_doc.FINANCE_OPTIONS_SUMMARY,
    description=options_doc.FINANCE_OPTIONS_DESC,
    responses=options_doc.BASE_RESPONSES,
)
async def get_finance_options(
    use_case: GetAppOptionsUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[FinanceOptionsRead]:
    return ResponseSchema[FinanceOptionsRead](data=use_case.execute().finance)
