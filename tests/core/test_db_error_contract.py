"""共用 DatabaseError／commit failure 的 runtime contract。

經 ASGI route 的完整 500 envelope，以及 get_db 在 commit 失敗時的 rollback。
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError
from app.core.exceptions.handler import register_exception_handlers
from app.database import postgres

_CANARY = "private-db-canary@example.com"


class _UniqueViolationError(Exception):
    constraint_name = "uq_users_email"


def _make_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/database-error")
    async def database_error() -> None:
        error = IntegrityError(
            "INSERT INTO users (email) VALUES (:email)", {"email": _CANARY}, _UniqueViolationError("dup")
        )
        raise DatabaseError() from error

    @app.get("/raw-sqlalchemy-error")
    async def raw_sqlalchemy_error() -> None:
        raise OperationalError("SELECT secret", {"email": _CANARY}, Exception(_CANARY))

    return app


@pytest.fixture
def client() -> AsyncClient:
    transport = ASGITransport(app=_make_app(), raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.unit
async def test_database_error_given_asgi_route_will_return_full_500_envelope_without_db_detail(
    client: AsyncClient,
) -> None:
    response = await client.get("/database-error")

    body = response.json()
    assert response.status_code == 500
    assert body["result"] is False
    assert body["code"] == "DB_ERROR"
    assert body["message"] == "資料庫操作失敗"
    assert body["data"] is None
    assert _CANARY not in response.text


@pytest.mark.unit
async def test_unhandled_sqlalchemy_error_given_asgi_route_will_return_generic_500_without_sql_parameters(
    client: AsyncClient,
) -> None:
    response = await client.get("/raw-sqlalchemy-error")

    body = response.json()
    assert response.status_code == 500
    assert body["code"] == "INTERNAL_SERVER_ERROR"
    assert body["message"] == "系統發生未預期錯誤，請聯繫管理員"
    assert _CANARY not in response.text


@pytest.mark.unit
async def test_get_db_given_commit_failure_will_rollback_and_reraise(monkeypatch: pytest.MonkeyPatch) -> None:
    session = AsyncMock(spec=AsyncSession)
    session.in_transaction = MagicMock(return_value=True)
    session.commit = AsyncMock(side_effect=OperationalError("COMMIT", {}, Exception("commit failed")))
    # async context manager 替身需自訂 __aenter__/__aexit__，無合適 spec 類別
    session_cm = MagicMock()
    session_cm.__aenter__ = AsyncMock(return_value=session)
    session_cm.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr(postgres, "AsyncSessionLocal", MagicMock(return_value=session_cm))

    dependency = postgres.get_db()
    await anext(dependency)
    with pytest.raises(OperationalError):
        await anext(dependency)

    session.commit.assert_awaited_once()
    session.rollback.assert_awaited_once()
