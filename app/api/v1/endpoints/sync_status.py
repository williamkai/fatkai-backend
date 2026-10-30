from fastapi import APIRouter

from app.api.dependencies import CurrentUser, GetSyncStatusUseCaseDep
from app.api.v1.docs import sync_status_doc
from app.shared.base_schema import ResponseSchema
from app.use_cases.sync.schemas import SyncStatusResponse

router = APIRouter()


@router.get(
    "/status",
    response_model=ResponseSchema[SyncStatusResponse],
    summary=sync_status_doc.GET_STATUS_SUMMARY,
    description=sync_status_doc.GET_STATUS_DESC,
    responses=sync_status_doc.GET_STATUS_RESPONSES,
)
async def get_sync_status(
    use_case: GetSyncStatusUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[SyncStatusResponse]:
    result = await use_case.execute(
        user_id=current_user.user_id,
        active_modules=current_user.active_modules,
        is_admin=current_user.is_admin,
    )
    return ResponseSchema[SyncStatusResponse](data=result)
