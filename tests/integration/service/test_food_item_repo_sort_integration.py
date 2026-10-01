# tests/integration/service/test_food_item_repo_sort_integration.py
"""FoodItemRepository「我的優先」排序整合測試（S10）。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.features.nutrition.repositories import FoodItemRepository
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_search_foods_given_null_creator_will_sort_own_items_first(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """S10：creator_id 為 NULL 的公開食物（系統內建／建立者已刪）不可排到自己的項目前面。"""
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = FoodItemRepository(session)
        for name, creator_id in (("a系統食物", None), ("b我的食物", credentials.user_id)):
            await repository.create(
                {
                    "name": name,
                    "creator_id": creator_id,
                    "last_editor_id": creator_id,
                    "is_public": True,
                    "parent_id": None,
                    "client_uuid": uuid4(),
                }
            )
        await session.flush()

        page = await repository.search_foods(credentials.user_id, sort_by="name", order="asc")

        assert [item.name for item in page.items] == ["b我的食物", "a系統食物"]
