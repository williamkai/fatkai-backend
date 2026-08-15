from fastapi import APIRouter

from app.api.v1.endpoints.chat import chat_message, chat_room, chat_room_ws

chat_router = APIRouter()
chat_router.include_router(chat_room.router, prefix="/chat/rooms", tags=["Chat"])
chat_router.include_router(chat_message.router, prefix="/chat/rooms", tags=["Chat"])
chat_router.include_router(chat_room_ws.router, prefix="/chat/rooms", tags=["Chat"])


def register_routes(api_router: APIRouter) -> None:
    """掛載聊天室相關路由。"""
    api_router.include_router(chat_router)
