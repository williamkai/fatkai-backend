# tests/services/test_date_invite_location_repo_finalize.py
"""DateInviteLocationRepository.mark_finalized：兩個 UPDATE 都必須限定在該任務（invite_id）範圍內。"""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.date_invite.repositories import DateInviteLocationRepository


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mark_finalized_given_two_updates_will_scope_both_by_invite_id() -> None:
    db = AsyncMock(spec=AsyncSession)

    await DateInviteLocationRepository(db).mark_finalized(7, 11, {"name": "A"})

    assert db.execute.await_count == 2
    for call in db.execute.await_args_list:
        sql = str(call.args[0].compile(dialect=postgresql.dialect()))
        assert "invite_id" in sql
