from fastapi import APIRouter

from app.api.dependencies import DateInviteGuestRateLimitDep, DateInviteGuestServiceDep
from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit, GuestRsvpRequest, GuestViewRead
from app.shared.base_schema import ResponseSchema

# 全檔 Public；靠 token 存取，不掛 CurrentUser／require_module，僅掛 Rate Limit 防濫用

router = APIRouter()


@router.get("/{token}", response_model=ResponseSchema[GuestViewRead], summary="依 token 取得目前應顯示的畫面")
async def get_guest_view(
    token: str,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.get_view(token)
    return ResponseSchema[GuestViewRead](data=result)


@router.post("/{token}/response", response_model=ResponseSchema[GuestViewRead], summary="定案前提交／覆蓋回覆")
async def submit_guest_response(
    token: str,
    data: GuestResponseSubmit,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.submit_response(token, data)
    return ResponseSchema[GuestViewRead](data=result)


@router.post("/{token}/rsvp", response_model=ResponseSchema[GuestViewRead], summary="定案後確認出席或撤回")
async def submit_guest_rsvp(
    token: str,
    data: GuestRsvpRequest,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.rsvp(token, data)
    return ResponseSchema[GuestViewRead](data=result)
