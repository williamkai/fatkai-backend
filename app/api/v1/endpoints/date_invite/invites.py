from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, DateInviteServiceDep, DateLocationServiceDep, FinalizeDateInviteUseCaseDep
from app.api.v1.docs.date_invite import finalized_location as finalized_location_doc
from app.api.v1.docs.date_invite import invites as invites_doc
from app.features.date_invite.schemas.finalize_schema import FinalizeRequest
from app.features.date_invite.schemas.guest_schema import GuestCreate, GuestRead
from app.features.date_invite.schemas.invite_schema import (
    InviteCreate,
    InviteListRead,
    InviteLocationInput,
    InviteLocationsBatchUpdate,
    InviteRead,
    InviteUpdate,
)
from app.features.date_invite.schemas.location_schema import FinalizedLocationUpdate, LocationRead
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.post(
    "/",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.CREATE_SUMMARY,
    description=invites_doc.CREATE_DESC,
    responses=invites_doc.CREATE_RESPONSES,
)
async def create_invite(
    data: InviteCreate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.create_invite(host_user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[InviteRead](data=result)


@router.get(
    "/",
    response_model=PageResponseSchema[InviteListRead],
    summary=invites_doc.LIST_SUMMARY,
    description=invites_doc.LIST_DESC,
    responses=invites_doc.LIST_RESPONSES,
)
async def list_invites(
    service: DateInviteServiceDep,
    current_user: CurrentUser,
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=20, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[InviteListRead]:
    result = await service.list_invites(host_user_id=current_user.user_id, page=page, per_page=per_page)
    return PageResponseSchema[InviteListRead](data=result)


@router.get(
    "/{invite_id}",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.GET_SUMMARY,
    description=invites_doc.GET_DESC,
    responses=invites_doc.GET_RESPONSES,
)
async def get_invite(
    invite_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.get_invite(host_user_id=current_user.user_id, invite_id=invite_id)
    return ResponseSchema[InviteRead](data=result)


@router.patch(
    "/{invite_id}",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.UPDATE_SUMMARY,
    description=invites_doc.UPDATE_DESC,
    responses=invites_doc.UPDATE_RESPONSES,
)
async def update_invite(
    invite_id: int,
    data: InviteUpdate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.update_invite(host_user_id=current_user.user_id, invite_id=invite_id, obj_in=data)
    return ResponseSchema[InviteRead](data=result)


@router.patch(
    "/{invite_id}/locations",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.UPDATE_LOCATIONS_SUMMARY,
    description=invites_doc.UPDATE_LOCATIONS_DESC,
    responses=invites_doc.UPDATE_LOCATIONS_RESPONSES,
)
async def update_invite_locations(
    invite_id: int,
    data: InviteLocationsBatchUpdate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.update_invite_locations(host_user_id=current_user.user_id, invite_id=invite_id, obj_in=data)
    return ResponseSchema[InviteRead](data=result)


@router.post(
    "/{invite_id}/locations",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.ADD_LOCATION_SUMMARY,
    description=invites_doc.ADD_LOCATION_DESC,
    responses=invites_doc.ADD_LOCATION_RESPONSES,
)
async def add_invite_location(
    invite_id: int,
    data: InviteLocationInput,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.add_invite_location(host_user_id=current_user.user_id, invite_id=invite_id, obj_in=data)
    return ResponseSchema[InviteRead](data=result)


@router.delete(
    "/{invite_id}/locations/{invite_location_id}",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.REMOVE_LOCATION_SUMMARY,
    description=invites_doc.REMOVE_LOCATION_DESC,
    responses=invites_doc.REMOVE_LOCATION_RESPONSES,
)
async def remove_invite_location(
    invite_id: int,
    invite_location_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.remove_invite_location(
        host_user_id=current_user.user_id, invite_id=invite_id, invite_location_id=invite_location_id
    )
    return ResponseSchema[InviteRead](data=result)


@router.delete(
    "/{invite_id}",
    response_model=ResponseSchema[bool],
    summary=invites_doc.DELETE_SUMMARY,
    description=invites_doc.DELETE_DESC,
    responses=invites_doc.DELETE_RESPONSES,
)
async def delete_invite(
    invite_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_invite(host_user_id=current_user.user_id, invite_id=invite_id)
    return ResponseSchema[bool](data=result)


@router.post(
    "/{invite_id}/guests",
    response_model=ResponseSchema[GuestRead],
    summary=invites_doc.ADD_GUEST_SUMMARY,
    description=invites_doc.ADD_GUEST_DESC,
    responses=invites_doc.ADD_GUEST_RESPONSES,
)
async def add_guest(
    invite_id: int,
    data: GuestCreate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GuestRead]:
    result = await service.add_guest(host_user_id=current_user.user_id, invite_id=invite_id, obj_in=data)
    return ResponseSchema[GuestRead](data=result)


@router.delete(
    "/{invite_id}/guests/{guest_id}",
    response_model=ResponseSchema[bool],
    summary=invites_doc.REMOVE_GUEST_SUMMARY,
    description=invites_doc.REMOVE_GUEST_DESC,
    responses=invites_doc.REMOVE_GUEST_RESPONSES,
)
async def remove_guest(
    invite_id: int,
    guest_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.remove_guest(host_user_id=current_user.user_id, invite_id=invite_id, guest_id=guest_id)
    return ResponseSchema[bool](data=result)


@router.post(
    "/{invite_id}/finalize",
    response_model=ResponseSchema[InviteRead],
    summary=invites_doc.FINALIZE_SUMMARY,
    description=invites_doc.FINALIZE_DESC,
    responses=invites_doc.FINALIZE_RESPONSES,
)
async def finalize_invite(
    invite_id: int,
    data: FinalizeRequest,
    use_case: FinalizeDateInviteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await use_case.execute(host_user_id=current_user.user_id, invite_id=invite_id, payload=data)
    return ResponseSchema[InviteRead](data=result)


@router.patch(
    "/{invite_id}/finalized-location",
    response_model=ResponseSchema[LocationRead],
    summary=finalized_location_doc.UPDATE_SUMMARY,
    description=finalized_location_doc.UPDATE_DESC,
    responses=finalized_location_doc.UPDATE_RESPONSES,
)
async def update_finalized_location(
    invite_id: int,
    data: FinalizedLocationUpdate,
    service: DateLocationServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[LocationRead]:
    result = await service.update_finalized_location(current_user.user_id, invite_id, data)
    return ResponseSchema[LocationRead](data=result)
