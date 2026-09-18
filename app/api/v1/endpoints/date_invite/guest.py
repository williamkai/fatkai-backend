from fastapi import APIRouter

from app.api.dependencies import DateInviteGuestRateLimitDep, DateInviteGuestServiceDep
from app.api.v1.docs.date_invite import guest as guest_doc
from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit, GuestRsvpRequest, GuestViewRead
from app.shared.base_schema import ResponseSchema

# 全檔 Public；靠 token 存取，不掛 CurrentUser／require_module，僅掛 Rate Limit 防濫用

router = APIRouter()


@router.get(
    "/{token}",
    response_model=ResponseSchema[GuestViewRead],
    summary=guest_doc.GET_VIEW_SUMMARY,
    description=guest_doc.GET_VIEW_DESC,
    responses=guest_doc.GET_VIEW_RESPONSES,
)
async def get_guest_view(
    token: str,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.get_view(token)
    return ResponseSchema[GuestViewRead](data=result)


@router.post(
    "/{token}/response",
    response_model=ResponseSchema[GuestViewRead],
    summary=guest_doc.SUBMIT_RESPONSE_SUMMARY,
    description=guest_doc.SUBMIT_RESPONSE_DESC,
    responses=guest_doc.SUBMIT_RESPONSE_RESPONSES,
)
async def submit_guest_response(
    token: str,
    data: GuestResponseSubmit,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.submit_response(token, data)
    return ResponseSchema[GuestViewRead](data=result)


@router.post(
    "/{token}/rsvp",
    response_model=ResponseSchema[GuestViewRead],
    summary=guest_doc.SUBMIT_RSVP_SUMMARY,
    description=guest_doc.SUBMIT_RSVP_DESC,
    responses=guest_doc.SUBMIT_RSVP_RESPONSES,
)
async def submit_guest_rsvp(
    token: str,
    data: GuestRsvpRequest,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.rsvp(token, data)
    return ResponseSchema[GuestViewRead](data=result)
