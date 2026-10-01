# tests/integration/service/test_exercise_repo_integration.py
"""ExerciseRepository 整合測試：驗證 is_exercise_exists 與 DB partial unique index 語意一致（M-R2-01、R-065）。"""

from __future__ import annotations

from collections.abc import Awaitable
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DatabaseError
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
            "client_uuid": uuid4(),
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
        assert await repository.is_exercise_exists("划船", "背") is True
        assert await repository.is_exercise_exists("划船", None) is False
        assert await repository.is_exercise_exists("划船", "") is False


async def test_is_exercise_exists_given_empty_part_slot_will_match_null_and_blank(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """is_exercise_exists：空部位槽位時，NULL 與空字串視為同一衝突鍵。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="波比跳", part=None)
        assert await repository.is_exercise_exists("波比跳", None) is True
        assert await repository.is_exercise_exists("波比跳", "") is True
        assert await repository.is_exercise_exists("波比跳", "全身") is False


async def test_is_exercise_exists_given_different_parts_will_not_conflict(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """is_exercise_exists：已有空部位槽位時，查詢不同部位不應視為衝突。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="划船", part=None)
        assert await repository.is_exercise_exists("划船", "背") is False


async def _create_fork(repository: ExerciseRepository, *, user_id: int, parent_id: int) -> int:
    fork = await repository.create(
        {
            "name": "分支",
            "part": None,
            "creator_id": user_id,
            "last_editor_id": user_id,
            "is_public": False,
            "parent_id": parent_id,
            "client_uuid": uuid4(),
        }
    )
    return fork.id


async def _assert_unique_violation(session: AsyncSession, create: Awaitable[object]) -> None:
    with pytest.raises(DatabaseError) as exc_info:
        async with session.begin_nested():
            await create
    assert isinstance(exc_info.value.__cause__, IntegrityError)


async def test_public_root_unique_index_given_case_or_blank_part_duplicate_will_reject_until_soft_deleted(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-065：uq_exercise_public_root_active 以 lower(name)／COALESCE(part, '') 比對 active root；軟刪後可重建。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="Bench", part=None)
        root = await repository.get_public_by_name_and_part("Bench", None)
        assert root is not None

        await _assert_unique_violation(
            session,
            _create_root_exercise(session, repository, user_id=credentials.user_id, name="bench", part=""),
        )
        await repository.soft_delete(root.id)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="bench", part="")


async def test_fork_unique_index_given_second_active_fork_will_reject_until_first_soft_deleted(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """R-065：uq_exercise_fork_active 限制同一 User 對同一來源只有一個 active Fork；軟刪後可再 Fork。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        await _create_root_exercise(session, repository, user_id=credentials.user_id, name="引體向上", part="背")
        root = await repository.get_public_by_name_and_part("引體向上", "背")
        assert root is not None
        # SAVEPOINT 回滾會讓 session 內物件過期，之後再讀屬性會觸發同步 lazy load，先取出 id
        root_id = root.id
        first_fork_id = await _create_fork(repository, user_id=credentials.user_id, parent_id=root_id)

        await _assert_unique_violation(
            session, _create_fork(repository, user_id=credentials.user_id, parent_id=root_id)
        )
        await repository.soft_delete(first_fork_id)
        assert await _create_fork(repository, user_id=credentials.user_id, parent_id=root_id) != first_fork_id


async def test_search_exercises_given_null_creator_will_sort_own_items_first(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """S10：「我的優先」排序遇到 creator_id 為 NULL 的項目（系統內建／建立者已刪）不可排到自己的項目前面。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = ExerciseRepository(session)
        for name, creator_id in (("a系統動作", None), ("b我的動作", credentials.user_id)):
            await repository.create(
                {
                    "name": name,
                    "part": "腿",
                    "creator_id": creator_id,
                    "last_editor_id": creator_id,
                    "is_public": True,
                    "parent_id": None,
                    "client_uuid": uuid4(),
                }
            )
        await session.flush()

        page = await repository.search_exercises(credentials.user_id, sort_by="name", order="asc")

        assert [item.name for item in page.items] == ["b我的動作", "a系統動作"]
