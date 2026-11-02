"""餐廳設定的單列約束（issue #20 第 4 節情境 6）：migration 已建立 id = 1，表內不能再有第二列。"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import build_restaurant_settings

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest.mark.parametrize(
    ("row_id", "constraint"),
    [
        pytest.param(2, "ck_restaurant_settings_single_row", id="other-id"),
        pytest.param(1, "restaurant_settings_pkey", id="same-id"),
    ],
)
async def test_restaurant_settings_table_given_second_row_will_reject(
    transactional_session_factory: AsyncSessionFactory, row_id: int, constraint: str
) -> None:
    async with transactional_session_factory() as session, session.begin_nested():
        session.add(build_restaurant_settings(id=row_id))
        with pytest.raises(IntegrityError, match=constraint):
            await session.flush()
