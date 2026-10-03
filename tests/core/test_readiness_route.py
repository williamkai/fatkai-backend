import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.exceptions.handler import register_exception_handlers
from app.core.exceptions.types import DatabaseError
from app.core.setup import routing
from app.core.setup.routing import init_system_routes


async def _ok() -> None:
    return None


async def _fail() -> None:
    raise DatabaseError()


def _client() -> AsyncClient:
    app = FastAPI()
    register_exception_handlers(app)
    init_system_routes(app)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.unit
async def test_ready_given_db_and_redis_ok_will_return_200(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routing, "check_db_connection", _ok)
    monkeypatch.setattr(routing.redis_manager, "check_connection", _ok)

    resp = await _client().get("/ready")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.unit
@pytest.mark.parametrize("failing", ["db", "redis"])
async def test_ready_given_dependency_down_will_return_503_without_details(
    monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    monkeypatch.setattr(routing, "check_db_connection", _fail if failing == "db" else _ok)
    monkeypatch.setattr(routing.redis_manager, "check_connection", _fail if failing == "redis" else _ok)

    resp = await _client().get("/ready")

    assert resp.status_code == 503
    assert resp.json()["code"] == "SYS_UNAVAILABLE"
    assert "postgres" not in resp.text.lower() and "redis" not in resp.text.lower()


@pytest.mark.unit
async def test_health_given_dependency_down_will_still_return_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routing, "check_db_connection", _fail)

    resp = await _client().get("/health")

    assert resp.status_code == 200
