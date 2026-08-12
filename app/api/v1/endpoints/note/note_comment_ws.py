from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.api.dependencies import CommentUseCaseDep, ConnectionManagerDep
from app.core.exceptions import NotFoundError
from app.features.note.constants import note_comments_channel

# 留言即時推播；比照 note_comment 的讀取語意免登入，只驗證 note_id 為公開筆記；掛載於 /v1/notes

router = APIRouter()


@router.websocket("/{note_id}/ws")
async def note_comments_ws(
    websocket: WebSocket,
    note_id: int,
    use_case: CommentUseCaseDep,
    hub: ConnectionManagerDep,
) -> None:
    try:
        await use_case.ensure_commentable_note(note_id)
    except NotFoundError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    room = note_comments_channel(note_id)
    hub.connect(room, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(room, websocket)
