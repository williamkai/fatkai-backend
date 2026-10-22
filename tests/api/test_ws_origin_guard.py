"""WebSocket 握手 Origin 白名單檢查：白名單內通過、不在白名單或缺 Origin 於握手前拒絕。"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import APIRouter, Depends, FastAPI, WebSocket, status
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.dependencies import require_ws_origin
from app.core.config import settings

_ALLOWED = "https://app.example.com"

router = APIRouter()


@router.websocket("/ws", dependencies=[Depends(require_ws_origin)])
async def _echo_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    await websocket.send_text("ok")
    await websocket.close()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [f"{_ALLOWED}/"])
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app)


@pytest.mark.unit
def test_ws_origin_given_allowed_origin_will_connect(client: TestClient) -> None:
    with client.websocket_connect("/ws", headers={"origin": _ALLOWED}) as ws:
        assert ws.receive_text() == "ok"


@pytest.mark.unit
def test_ws_origin_given_origin_not_in_whitelist_will_reject_handshake(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/ws", headers={"origin": "https://evil.example.com"}),
    ):
        pass
    assert caught.value.code == status.WS_1008_POLICY_VIOLATION


@pytest.mark.unit
def test_ws_origin_given_missing_origin_will_reject_handshake(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as caught, client.websocket_connect("/ws"):
        pass
    assert caught.value.code == status.WS_1008_POLICY_VIOLATION


@pytest.mark.unit
def test_ws_origin_given_empty_whitelist_will_skip_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [])
    app = FastAPI()
    app.include_router(router)
    with TestClient(app).websocket_connect("/ws") as ws:
        assert ws.receive_text() == "ok"


@pytest.mark.unit
def test_ws_origin_given_real_ws_routes_will_all_declare_origin_guard() -> None:
    from fastapi.routing import APIWebSocketRoute

    from app.api.v1.endpoints.chat import chat_room_ws
    from app.api.v1.endpoints.note import note_comment_ws

    routes = [r for m in (chat_room_ws, note_comment_ws) for r in m.router.routes if isinstance(r, APIWebSocketRoute)]
    assert len(routes) == 2
    for route in routes:
        assert any(dep.call is require_ws_origin for dep in route.dependant.dependencies)
