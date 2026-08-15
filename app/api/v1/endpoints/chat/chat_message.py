from fastapi import APIRouter, Depends

from app.api.dependencies import ChatMessageServiceDep, ChatMessageWriteRateLimitDep, CurrentUser
from app.api.v1.docs.chat import chat_message as chat_message_doc
from app.features.chat.schemas.chat_message_schema import ChatMessageListParams, ChatMessageRead, ChatMessageUpdate
from app.shared.base_schema import ResponseSchema

router = APIRouter()


@router.get(
    "/{room_id}/messages",
    response_model=ResponseSchema[list[ChatMessageRead]],
    summary=chat_message_doc.LIST_SUMMARY,
    description=chat_message_doc.LIST_DESC,
    responses=chat_message_doc.LIST_RESPONSES,
)
async def list_messages(
    room_id: int,
    service: ChatMessageServiceDep,
    current_user: CurrentUser,
    params: ChatMessageListParams = Depends(),
) -> ResponseSchema[list[ChatMessageRead]]:
    result = await service.list_messages(current_user, room_id, params)
    return ResponseSchema[list[ChatMessageRead]](data=result)


@router.patch(
    "/{room_id}/messages/{message_id}",
    response_model=ResponseSchema[ChatMessageRead],
    summary=chat_message_doc.UPDATE_SUMMARY,
    description=chat_message_doc.UPDATE_DESC,
    responses=chat_message_doc.UPDATE_RESPONSES,
)
async def update_message(
    room_id: int,
    message_id: int,
    data: ChatMessageUpdate,
    service: ChatMessageServiceDep,
    current_user: CurrentUser,
    _: ChatMessageWriteRateLimitDep,
) -> ResponseSchema[ChatMessageRead]:
    result = await service.update_message(current_user, room_id, message_id, data)
    return ResponseSchema[ChatMessageRead](data=result)


@router.delete(
    "/{room_id}/messages/{message_id}",
    response_model=ResponseSchema[bool],
    summary=chat_message_doc.DELETE_SUMMARY,
    description=chat_message_doc.DELETE_DESC,
    responses=chat_message_doc.DELETE_RESPONSES,
)
async def delete_message(
    room_id: int,
    message_id: int,
    service: ChatMessageServiceDep,
    current_user: CurrentUser,
    _: ChatMessageWriteRateLimitDep,
) -> ResponseSchema[bool]:
    result = await service.delete_message(current_user, room_id, message_id)
    return ResponseSchema[bool](data=result)
