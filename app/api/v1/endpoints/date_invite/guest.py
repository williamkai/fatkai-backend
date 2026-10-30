from typing import Annotated

from fastapi import APIRouter, Header

from app.api.dependencies import (
    DateInviteGuestAvailableDep,
    DateInviteGuestRateLimitDep,
    DateInviteGuestServiceDep,
)
from app.api.v1.docs.date_invite import guest as guest_doc
from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit, GuestRsvpRequest, GuestViewRead
from app.shared.base_schema import ResponseSchema

# 全檔 Public；靠 token 存取，不掛 CurrentUser／require_module，檢查 Host 狀態、Module 維護與 Rate Limit
# token 放在 X-Guest-Token header，不進 URL，避免寫入 Nginx／應用程式 access log

GuestTokenHeader = Annotated[
    str,
    Header(
        alias="X-Guest-Token",
        min_length=1,
        max_length=255,
        description="訪客專屬 token（由 Host 分享連結的 `#tk=` 取得）",
    ),
]

router = APIRouter()


@router.get(
    "/view",
    response_model=ResponseSchema[GuestViewRead],
    summary=guest_doc.GET_VIEW_SUMMARY,
    description=guest_doc.GET_VIEW_DESC,
    responses=guest_doc.GET_VIEW_RESPONSES,
)
async def get_guest_view(
    token: GuestTokenHeader,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
    _available: DateInviteGuestAvailableDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.get_view(token)
    return ResponseSchema[GuestViewRead](data=result)


@router.post(
    "/response",
    response_model=ResponseSchema[GuestViewRead],
    summary=guest_doc.SUBMIT_RESPONSE_SUMMARY,
    description=guest_doc.SUBMIT_RESPONSE_DESC,
    responses=guest_doc.SUBMIT_RESPONSE_RESPONSES,
)
async def submit_guest_response(
    token: GuestTokenHeader,
    data: GuestResponseSubmit,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
    _available: DateInviteGuestAvailableDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.submit_response(token, data)
    return ResponseSchema[GuestViewRead](data=result)


@router.post(
    "/rsvp",
    response_model=ResponseSchema[GuestViewRead],
    summary=guest_doc.SUBMIT_RSVP_SUMMARY,
    description=guest_doc.SUBMIT_RSVP_DESC,
    responses=guest_doc.SUBMIT_RSVP_RESPONSES,
)
async def submit_guest_rsvp(
    token: GuestTokenHeader,
    data: GuestRsvpRequest,
    service: DateInviteGuestServiceDep,
    _: DateInviteGuestRateLimitDep,
    _available: DateInviteGuestAvailableDep,
) -> ResponseSchema[GuestViewRead]:
    result = await service.rsvp(token, data)
    return ResponseSchema[GuestViewRead](data=result)
