import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.core.exceptions.handler import register_exception_handlers
from app.core.setup.middleware import CorsOuterFastAPI

_ALLOWED_ORIGIN = "http://allowed.example"


def _make_app() -> FastAPI:
    app = CorsOuterFastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("boom")

    @app.get("/ok")
    async def ok() -> dict[str, str]:
        return {"status": "ok"}

    return app


@pytest.fixture
def cors_client(monkeypatch: pytest.MonkeyPatch) -> AsyncClient:
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [_ALLOWED_ORIGIN])
    transport = ASGITransport(app=_make_app(), raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.unit
async def test_unhandled_exception_given_allowed_origin_will_return_500_with_cors_headers(
    cors_client: AsyncClient,
) -> None:
    resp = await cors_client.get("/boom", headers={"Origin": _ALLOWED_ORIGIN})

    assert resp.status_code == 500
    assert resp.json()["code"] == "INTERNAL_SERVER_ERROR"
    assert resp.headers["access-control-allow-origin"] == _ALLOWED_ORIGIN
    assert resp.headers["access-control-allow-credentials"] == "true"


@pytest.mark.unit
async def test_unhandled_exception_given_disallowed_origin_will_not_return_cors_headers(
    cors_client: AsyncClient,
) -> None:
    resp = await cors_client.get("/boom", headers={"Origin": "http://evil.example"})

    assert resp.status_code == 500
    assert "access-control-allow-origin" not in resp.headers


@pytest.mark.unit
async def test_preflight_given_allowed_origin_will_return_cors_headers(cors_client: AsyncClient) -> None:
    resp = await cors_client.options(
        "/ok",
        headers={"Origin": _ALLOWED_ORIGIN, "Access-Control-Request-Method": "GET"},
    )

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == _ALLOWED_ORIGIN


@pytest.mark.unit
async def test_success_response_given_allowed_origin_will_return_credentialed_cors_headers(
    cors_client: AsyncClient,
) -> None:
    resp = await cors_client.get("/ok", headers={"Origin": _ALLOWED_ORIGIN})

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == _ALLOWED_ORIGIN
    assert resp.headers["access-control-allow-credentials"] == "true"
