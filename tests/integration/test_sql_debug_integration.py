"""SQL debug listener 與真實 async SQLAlchemy engine 的整合測試。"""

import pytest
from sqlalchemy import literal, select

from app.core.setup.sql_debug import (
    _unregister_sql_debug_listeners,
    bind_sql_count_to_session,
    get_sql_query_count,
    register_sql_debug_listeners,
    reset_sql_query_count,
)
from app.database.postgres import AsyncSessionLocal, engine

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_register_sql_debug_listeners_given_execute_will_increment_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "MODE", "development")
    monkeypatch.setattr(settings, "DEBUG_SQL", True)
    register_sql_debug_listeners(engine)
    try:
        reset_sql_query_count()
        async with AsyncSessionLocal() as session:
            bind_sql_count_to_session(session)
            await session.execute(select(literal(1)))

        assert get_sql_query_count() == 1
    finally:
        _unregister_sql_debug_listeners(engine)
