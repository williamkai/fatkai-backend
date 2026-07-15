# tests/integration/service/test_exercise_repo_integration.py
"""ExerciseRepository 整合測試：驗證 is_exercise_exists 與 DB partial unique index 語意一致（M-R2-01）。"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.repositories import ExerciseRepository
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _create_root_exercise(
    session: AsyncSession,
    repository: ExerciseRepository,
    *,
    user_id: int,
    name: str,
    part: str | None,
) -> None:
    await repository.create(
        {
            "name": name,
            "part": part,
            "creator_id": user_id,
            "last_editor_id": user_id,
            "is_public": True,
            "parent_id": None,
        }
    )
    await session.flush()


async def test_is_exercise_exists_given_named_part_will_not_match_empty_part_slot(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """is_exercise_exists：已有同名有部位時，查詢 part=None 不應視為衝突（M-R2-01）。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="划船", part="背")
        assert await repository.is_exercise_exists("划船", "背", credentials.user_id) is True
        assert await repository.is_exercise_exists("划船", None, credentials.user_id) is False
        assert await repository.is_exercise_exists("划船", "", credentials.user_id) is False


async def test_is_exercise_exists_given_empty_part_slot_will_match_null_and_blank(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """is_exercise_exists：空部位槽位時，NULL 與空字串視為同一衝突鍵。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="波比跳", part=None)
        assert await repository.is_exercise_exists("波比跳", None, credentials.user_id) is True
        assert await repository.is_exercise_exists("波比跳", "", credentials.user_id) is True
        assert await repository.is_exercise_exists("波比跳", "全身", credentials.user_id) is False


async def test_is_exercise_exists_given_different_parts_will_not_conflict(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """is_exercise_exists：已有空部位槽位時，查詢不同部位不應視為衝突。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="划船", part=None)
        assert await repository.is_exercise_exists("划船", "背", credentials.user_id) is False
