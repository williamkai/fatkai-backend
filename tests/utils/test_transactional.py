# tests/utils/test_transactional.py
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import transactional


@pytest.mark.asyncio
async def test_transactional_given_success_will_commit() -> None:
    session = AsyncMock(spec=AsyncSession)

    async with transactional(session):
        session.execute.assert_not_called()

    session.commit.assert_called_once()
    session.rollback.assert_not_called()


@pytest.mark.asyncio
async def test_transactional_given_exception_will_rollback() -> None:
    session = AsyncMock(spec=AsyncSession)

    with pytest.raises(RuntimeError, match="boom"):
        async with transactional(session):
            raise RuntimeError("boom")

    session.commit.assert_not_called()
    session.rollback.assert_called_once()
