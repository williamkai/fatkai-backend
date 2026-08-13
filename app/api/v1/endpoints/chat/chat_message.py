from fastapi import APIRouter, Depends

from app.api.dependencies import ChatMessageServiceDep, CurrentUser
from app.api.v1.docs.chat import chat_message as chat_message_doc
from app.features.chat.schemas.chat_message_schema import ChatMessageListParams, ChatMessageRead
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
