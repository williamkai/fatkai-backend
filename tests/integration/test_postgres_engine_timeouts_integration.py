"""app engine 連線層級逾時與真實 PostgreSQL 的整合測試。"""

import pytest
from sqlalchemy import text

from app.database.postgres import engine

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_engine_given_new_connection_will_apply_lock_and_statement_timeout() -> None:
    async with engine.connect() as connection:
        lock_timeout = (await connection.execute(text("SHOW lock_timeout"))).scalar_one()
        statement_timeout = (await connection.execute(text("SHOW statement_timeout"))).scalar_one()

    assert lock_timeout == "10s"
    assert statement_timeout == "1min"
