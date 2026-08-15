from fastapi import APIRouter

from app.api.v1.endpoints.note import note, note_comment, note_comment_ws, note_public

note_router = APIRouter()
note_router.include_router(note_public.router, prefix="/notes/public", tags=["Notes (Public)"])
note_router.include_router(note.router, prefix="/notes", tags=["Notes"])
note_router.include_router(note_comment.router, prefix="/notes", tags=["Notes (Comments)"])
note_router.include_router(note_comment_ws.router, prefix="/notes", tags=["Notes (Comments)"])


def register_routes(api_router: APIRouter) -> None:
    """掛載筆記相關路由（含公開筆記子前綴）。"""
    api_router.include_router(note_router)
