from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUser, DateInviteServiceDep, FinalizeDateInviteUseCaseDep
from app.features.date_invite.schemas.finalize_schema import FinalizeRequest
from app.features.date_invite.schemas.guest_schema import GuestCreate, GuestRead
from app.features.date_invite.schemas.invite_schema import InviteCreate, InviteListRead, InviteRead, InviteUpdate
from app.shared.base_schema import PageResponseSchema, ResponseSchema

router = APIRouter()


@router.post("/", response_model=ResponseSchema[InviteRead], summary="建立約會邀請任務")
async def create_invite(
    data: InviteCreate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.create_invite(host_user_id=current_user.user_id, obj_in=data)
    return ResponseSchema[InviteRead](data=result)


@router.get("/", response_model=PageResponseSchema[InviteListRead], summary="約會邀請任務列表")
async def list_invites(
    service: DateInviteServiceDep,
    current_user: CurrentUser,
    page: int = Query(default=1, ge=1, description="當前頁碼"),
    per_page: int = Query(default=20, ge=1, le=100, description="每頁筆數"),
) -> PageResponseSchema[InviteListRead]:
    result = await service.list_invites(host_user_id=current_user.user_id, page=page, per_page=per_page)
    return PageResponseSchema[InviteListRead](data=result)


@router.get("/{invite_id}", response_model=ResponseSchema[InviteRead], summary="約會邀請任務詳情")
async def get_invite(
    invite_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.get_invite(host_user_id=current_user.user_id, invite_id=invite_id)
    return ResponseSchema[InviteRead](data=result)


@router.patch("/{invite_id}", response_model=ResponseSchema[InviteRead], summary="編輯約會邀請任務（僅 open 狀態可用）")
async def update_invite(
    invite_id: int,
    data: InviteUpdate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await service.update_invite(host_user_id=current_user.user_id, invite_id=invite_id, obj_in=data)
    return ResponseSchema[InviteRead](data=result)


@router.delete("/{invite_id}", response_model=ResponseSchema[bool], summary="軟刪除約會邀請任務")
async def delete_invite(
    invite_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.delete_invite(host_user_id=current_user.user_id, invite_id=invite_id)
    return ResponseSchema[bool](data=result)


@router.post("/{invite_id}/guests", response_model=ResponseSchema[GuestRead], summary="新增受邀者，取得其專屬 token")
async def add_guest(
    invite_id: int,
    data: GuestCreate,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[GuestRead]:
    result = await service.add_guest(host_user_id=current_user.user_id, invite_id=invite_id, obj_in=data)
    return ResponseSchema[GuestRead](data=result)


@router.delete("/{invite_id}/guests/{guest_id}", response_model=ResponseSchema[bool], summary="移除受邀者連結")
async def remove_guest(
    invite_id: int,
    guest_id: int,
    service: DateInviteServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[bool]:
    result = await service.remove_guest(host_user_id=current_user.user_id, invite_id=invite_id, guest_id=guest_id)
    return ResponseSchema[bool](data=result)


@router.post("/{invite_id}/finalize", response_model=ResponseSchema[InviteRead], summary="定案地點與日期時段")
async def finalize_invite(
    invite_id: int,
    data: FinalizeRequest,
    use_case: FinalizeDateInviteUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[InviteRead]:
    result = await use_case.execute(host_user_id=current_user.user_id, invite_id=invite_id, payload=data)
    return ResponseSchema[InviteRead](data=result)
