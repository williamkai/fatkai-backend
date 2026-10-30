# tests/integration/service/test_image_transform_job_lock_integration.py
"""ImageTransformJobRepository per-user advisory lock 整合測試。"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.features.image_transform.constants import JOB_CREATE_LOCK_NAMESPACE
from app.features.image_transform.repositories.image_transform_job_repo import ImageTransformJobRepository
from tests.support.integration_database import AsyncSessionFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_lock_user_job_creation_given_user_will_hold_transaction_level_advisory_lock_for_that_user(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """鎖以 (namespace, user_id) 為鍵並持有到交易結束，才能序列化同一使用者的「計數 → 建立」。"""
    async with transactional_session_factory() as session:
        await ImageTransformJobRepository(session).lock_user_job_creation(987_654)

        held = await session.scalar(
            text(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted "
                "AND classid = :ns AND objid = :uid AND pid = pg_backend_pid()"
            ),
            {"ns": JOB_CREATE_LOCK_NAMESPACE, "uid": 987_654},
        )

        assert held == 1
