# tests/integration/service/test_user_email_case_integration.py
"""UserRepository email 比對大小寫不敏感整合測試（S6）：相容既有大小寫混用的資料列。"""

from __future__ import annotations

import pytest
from sqlalchemy import update

from app.features.user.models import User
from app.features.user.repositories import UserRepository
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_email_lookups_given_legacy_mixed_case_row_will_match_case_insensitively(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """舊資料以大小寫混用儲存時，Google 登入綁定與註冊衝突檢查仍要找得到（不能重複建立帳號）。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        await session.execute(
            update(User).where(User.id == credentials.user_id).values(email="Legacy.Mixed@Example.com")
        )
        repo = UserRepository(session)

        found = await repo.get_by_email("legacy.mixed@example.com")
        conflicts = await repo.get_registration_conflicts(email="LEGACY.MIXED@example.com", username="someone_else")

        assert found is not None
        assert found.id == credentials.user_id
        assert conflicts.email_exists is True
        assert conflicts.username_exists is False
