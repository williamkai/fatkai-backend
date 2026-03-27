# tests/utility/test_transactional.py
from unittest.mock import AsyncMock

import pytest

from app.database.postgres import transactional


@pytest.mark.asyncio
async def test_transactional_commits_on_success() -> None:
    session = AsyncMock()

    async with transactional(session):
        session.execute.assert_not_called()

    session.commit.assert_called_once()
    session.rollback.assert_not_called()


@pytest.mark.asyncio
async def test_transactional_rolls_back_on_exception() -> None:
    session = AsyncMock()

    with pytest.raises(RuntimeError, match="boom"):
        async with transactional(session):
            raise RuntimeError("boom")

    session.commit.assert_not_called()
    session.rollback.assert_called_once()

