# tests/integration/service/test_food_item_repo_sort_integration.py
"""FoodItemRepository「我的優先」排序整合測試（S10）。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import update

from app.features.nutrition.models import DietLog, FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.shared.constants import SearchScope
from app.utils.date_utils import now_utc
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


async def _create_food(
    repository: FoodItemRepository,
    name: str,
    creator_id: int | None,
    *,
    is_public: bool = True,
    parent_id: int | None = None,
    brand: str | None = None,
) -> int:
    food = await repository.create(
        {
            "name": name,
            "brand": brand,
            "creator_id": creator_id,
            "last_editor_id": creator_id,
            "is_public": is_public,
            "parent_id": parent_id,
            "client_uuid": uuid4(),
        }
    )
    await repository.db.flush()
    return food.id


async def test_search_foods_given_mine_first_false_will_not_pin_own_items(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = FoodItemRepository(session)
        await _create_food(repository, "a系統食物", None)
        await _create_food(repository, "b我的食物", credentials.user_id)

        page = await repository.search_foods(credentials.user_id, sort_by="name", order="asc", mine_first=False)

        assert [item.name for item in page.items] == ["a系統食物", "b我的食物"]


async def test_search_foods_given_keyword_will_rank_exact_prefix_contains_brand(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = FoodItemRepository(session)
        await _create_food(repository, "炸雞", None)
        await _create_food(repository, "雞胸肉", None)
        await _create_food(repository, "雞", None)
        await _create_food(repository, "沙拉", None, brand="雞舍")

        page = await repository.search_foods(credentials.user_id, keyword="雞", mine_first=False)

        assert [item.name for item in page.items] == ["雞", "雞胸肉", "炸雞", "沙拉"]


async def test_search_foods_given_nutrient_sort_will_ignore_relevance(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = FoodItemRepository(session)
        low = await _create_food(repository, "炸雞", None)
        high = await _create_food(repository, "雞", None)
        await repository.db.execute(update(FoodItem).where(FoodItem.id == low).values(calories=100))
        await repository.db.execute(update(FoodItem).where(FoodItem.id == high).values(calories=50))

        page = await repository.search_foods(
            credentials.user_id, keyword="雞", sort_by="calories", order="desc", mine_first=False
        )

        assert [item.id for item in page.items] == [low, high]


async def test_search_foods_given_public_scope_will_exclude_private(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()

    async with transactional_session_factory() as session:
        repository = FoodItemRepository(session)
        await _create_food(repository, "公開食物", None)
        await _create_food(repository, "我的私人", credentials.user_id, is_public=False)

        page = await repository.search_foods(credentials.user_id, scope=SearchScope.PUBLIC)

        assert [item.name for item in page.items] == ["公開食物"]


async def test_search_foods_given_unused_public_scope_will_exclude_forked_and_logged(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    credentials = await api_user_factory.create()
    user_id = credentials.user_id

    async with transactional_session_factory() as session:
        repository = FoodItemRepository(session)
        forked_source = await _create_food(repository, "已fork來源", None)
        await _create_food(repository, "fork版本", user_id, is_public=False, parent_id=forked_source)
        logged_source = await _create_food(repository, "已記錄來源", None)
        await _create_food(repository, "全新公開", None)
        deleted_log_source = await _create_food(repository, "只在已刪除紀錄出現", None)
        session.add(
            DietLog(
                user_id=user_id,
                food_item_id=deleted_log_source,
                meal_type="breakfast",
                record_at=now_utc(),
                client_uuid=uuid4(),
                snapshot_food_name="只在已刪除紀錄出現",
                deleted_at=now_utc(),
            )
        )
        session.add(
            DietLog(
                user_id=user_id,
                food_item_id=logged_source,
                meal_type="breakfast",
                record_at=now_utc(),
                client_uuid=uuid4(),
                snapshot_food_name="已記錄來源",
            )
        )
        await session.flush()

        page = await repository.search_foods(user_id, scope=SearchScope.UNUSED_PUBLIC)

        assert {item.name for item in page.items} == {"全新公開", "只在已刪除紀錄出現"}
