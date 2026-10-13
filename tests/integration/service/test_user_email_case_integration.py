# tests/integration/service/test_user_email_case_integration.py
"""users.email 小寫不變式整合測試（S6、S26）：資料庫以 CHECK 保證儲存值皆為小寫，查詢直接比對。"""

from __future__ import annotations

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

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


async def test_email_lookups_given_mixed_case_input_will_match_lowercase_stored_row(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """儲存值一律小寫；Google 登入綁定與註冊衝突檢查傳入大小寫混用的 email 仍要找得到。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        await session.execute(
            update(User).where(User.id == credentials.user_id).values(email="legacy.mixed@example.com")
        )
        repo = UserRepository(session)

        found = await repo.get_by_email("Legacy.Mixed@Example.com")
        conflicts = await repo.get_registration_conflicts(email="LEGACY.MIXED@example.com", username="someone_else")

        assert found is not None
        assert found.id == credentials.user_id
        assert conflicts.email_exists is True
        assert conflicts.username_exists is False


async def test_user_email_given_uppercase_value_will_be_rejected_by_database_check(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """繞過應用層入口（手動 SQL、未來新路徑）寫入大寫 email 時，資料庫要擋下，不可能產生大小寫重複帳號。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        with pytest.raises(IntegrityError, match="ck_users_email_lowercase"):
            await session.execute(
                update(User).where(User.id == credentials.user_id).values(email="Upper.Case@Example.com")
            )
