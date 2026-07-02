# tests/integration/service/test_exercise_repo_integration.py
"""ExerciseRepository 整合測試：驗證 is_exercise_exists 與 DB partial unique index 語意一致（M-R2-01）。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.postgres import AsyncSessionLocal
from app.features.fitness.repositories import ExerciseRepository

from .test_user_service_integration import _create_schema, _create_user, _drop_schema


async def _create_root_exercise(
    session: AsyncSession,
    *,
    user_id: int,
    name: str,
    part: str | None,
) -> None:
    repo = ExerciseRepository(session)
    await repo.create(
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


@pytest.mark.asyncio
async def test_is_exercise_exists_given_named_part_will_not_match_empty_part_slot() -> None:
    """is_exercise_exists：已有同名有部位時，查詢 part=None 不應視為衝突（M-R2-01）。"""
    if settings.MODE != "testing":
        pytest.skip("integration 僅在 MODE=testing 執行")

    suffix = uuid4().hex[:10]
    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            user_id = await _create_user(
                session,
                email=f"ex_repo_{suffix}@example.com",
                username=f"ex_repo_{suffix}",
            )
            await _create_root_exercise(session, user_id=user_id, name="划船", part="背")
            await session.commit()

        async with AsyncSessionLocal() as session:
            repo = ExerciseRepository(session)
            assert await repo.is_exercise_exists("划船", "背", user_id) is True
            assert await repo.is_exercise_exists("划船", None, user_id) is False
            assert await repo.is_exercise_exists("划船", "", user_id) is False
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_is_exercise_exists_given_empty_part_slot_will_match_null_and_blank() -> None:
    """is_exercise_exists：空部位槽位時，NULL 與空字串視為同一衝突鍵。"""
    if settings.MODE != "testing":
        pytest.skip("integration 僅在 MODE=testing 執行")

    suffix = uuid4().hex[:10]
    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            user_id = await _create_user(
                session,
                email=f"ex_repo2_{suffix}@example.com",
                username=f"ex_repo2_{suffix}",
            )
            await _create_root_exercise(session, user_id=user_id, name="波比跳", part=None)
            await session.commit()

        async with AsyncSessionLocal() as session:
            repo = ExerciseRepository(session)
            assert await repo.is_exercise_exists("波比跳", None, user_id) is True
            assert await repo.is_exercise_exists("波比跳", "", user_id) is True
            assert await repo.is_exercise_exists("波比跳", "全身", user_id) is False
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_is_exercise_exists_given_different_parts_will_not_conflict() -> None:
    """is_exercise_exists：已有空部位槽位時，查詢不同部位不應視為衝突。"""
    if settings.MODE != "testing":
        pytest.skip("integration 僅在 MODE=testing 執行")

    suffix = uuid4().hex[:10]
    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            user_id = await _create_user(
                session,
                email=f"ex_repo3_{suffix}@example.com",
                username=f"ex_repo3_{suffix}",
            )
            await _create_root_exercise(session, user_id=user_id, name="划船", part=None)
            await session.commit()

        async with AsyncSessionLocal() as session:
            repo = ExerciseRepository(session)
            assert await repo.is_exercise_exists("划船", "背", user_id) is False
    finally:
        await _drop_schema()
