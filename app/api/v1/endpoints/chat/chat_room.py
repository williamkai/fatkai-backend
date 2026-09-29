from fastapi import APIRouter, Depends

from app.api.dependencies import (
    ChatRoomCreateRateLimitDep,
    ChatRoomServiceDep,
    CurrentUser,
    KickMemberUseCaseDep,
    require_module,
)
from app.api.v1.docs.chat import chat_room as chat_room_doc
from app.features.chat.schemas.chat_room_member_schema import (
    ChatRoomMemberDisplayNameUpdate,
    ChatRoomMemberListParams,
    ChatRoomMemberRead,
)
from app.features.chat.schemas.chat_room_schema import (
    ChatRoomCreate,
    ChatRoomDetailRead,
    ChatRoomListItemRead,
    ChatRoomListParams,
    ChatRoomUpdate,
)
from app.shared.base_schema import PageResponseSchema, ResponseSchema
from app.shared.constants import ModuleCode

router = APIRouter()


@router.get(
    "",
    response_model=PageResponseSchema[ChatRoomListItemRead],
    summary=chat_room_doc.LIST_SUMMARY,
    description=chat_room_doc.LIST_DESC,
    responses=chat_room_doc.LIST_RESPONSES,
)
async def list_rooms(
    service: ChatRoomServiceDep,
    _: CurrentUser,
    params: ChatRoomListParams = Depends(),
) -> PageResponseSchema[ChatRoomListItemRead]:
    result = await service.list_rooms(params)
    return PageResponseSchema[ChatRoomListItemRead](data=result)


@router.get(
    "/{room_id}",
    response_model=ResponseSchema[ChatRoomDetailRead],
    summary=chat_room_doc.DETAIL_SUMMARY,
    description=chat_room_doc.DETAIL_DESC,
    responses=chat_room_doc.DETAIL_RESPONSES,
)
async def get_room_detail(
    room_id: int,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[ChatRoomDetailRead]:
    result = await service.get_room_detail(current_user, room_id)
    return ResponseSchema[ChatRoomDetailRead](data=result)


@router.post(
    "",
    response_model=ResponseSchema[ChatRoomListItemRead],
    summary=chat_room_doc.CREATE_SUMMARY,
    description=chat_room_doc.CREATE_DESC,
    responses=chat_room_doc.CREATE_RESPONSES,
    dependencies=[Depends(require_module(ModuleCode.CHAT))],
)
async def create_room(
    data: ChatRoomCreate,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
    _: ChatRoomCreateRateLimitDep,
) -> ResponseSchema[ChatRoomListItemRead]:
    result = await service.create_room(current_user, data)
    return ResponseSchema[ChatRoomListItemRead](data=result)


@router.patch(
    "/{room_id}",
    response_model=ResponseSchema[None],
    summary=chat_room_doc.UPDATE_SUMMARY,
    description=chat_room_doc.UPDATE_DESC,
    responses=chat_room_doc.UPDATE_RESPONSES,
)
async def update_room(
    room_id: int,
    data: ChatRoomUpdate,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[None]:
    await service.update_room(current_user, room_id, data)
    return ResponseSchema[None](data=None)


@router.delete(
    "/{room_id}",
    response_model=ResponseSchema[None],
    summary=chat_room_doc.DELETE_SUMMARY,
    description=chat_room_doc.DELETE_DESC,
    responses=chat_room_doc.DELETE_RESPONSES,
)
async def delete_room(
    room_id: int,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[None]:
    await service.delete_room(current_user, room_id)
    return ResponseSchema[None](data=None)


@router.patch(
    "/{room_id}/me",
    response_model=ResponseSchema[None],
    summary=chat_room_doc.SET_DISPLAY_NAME_SUMMARY,
    description=chat_room_doc.SET_DISPLAY_NAME_DESC,
    responses=chat_room_doc.SET_DISPLAY_NAME_RESPONSES,
)
async def set_display_name(
    room_id: int,
    data: ChatRoomMemberDisplayNameUpdate,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[None]:
    await service.set_display_name(current_user, room_id, data.display_name)
    return ResponseSchema[None](data=None)


@router.delete(
    "/{room_id}/members/{user_id}",
    response_model=ResponseSchema[None],
    summary=chat_room_doc.KICK_SUMMARY,
    description=chat_room_doc.KICK_DESC,
    responses=chat_room_doc.KICK_RESPONSES,
)
async def kick_member(
    room_id: int,
    user_id: int,
    use_case: KickMemberUseCaseDep,
    current_user: CurrentUser,
) -> ResponseSchema[None]:
    await use_case.execute(current_user, room_id, user_id)
    return ResponseSchema[None](data=None)


@router.get(
    "/{room_id}/members",
    response_model=PageResponseSchema[ChatRoomMemberRead],
    summary=chat_room_doc.LIST_MEMBERS_SUMMARY,
    description=chat_room_doc.LIST_MEMBERS_DESC,
    responses=chat_room_doc.LIST_MEMBERS_RESPONSES,
)
async def list_members(
    room_id: int,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
    params: ChatRoomMemberListParams = Depends(),
) -> PageResponseSchema[ChatRoomMemberRead]:
    result = await service.list_members(current_user, room_id, params)
    return PageResponseSchema[ChatRoomMemberRead](data=result)


@router.post(
    "/{room_id}/members/{user_id}/unban",
    response_model=ResponseSchema[None],
    summary=chat_room_doc.UNBAN_SUMMARY,
    description=chat_room_doc.UNBAN_DESC,
    responses=chat_room_doc.UNBAN_RESPONSES,
)
async def unban_member(
    room_id: int,
    user_id: int,
    service: ChatRoomServiceDep,
    current_user: CurrentUser,
) -> ResponseSchema[None]:
    await service.unban_member(current_user, room_id, user_id)
    return ResponseSchema[None](data=None)
