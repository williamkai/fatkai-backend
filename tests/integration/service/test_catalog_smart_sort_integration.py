"""驗證 SMART 只優先私人 Fork，公開項目不因建立者而提前。"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.fitness.models import Exercise
from app.features.fitness.repositories import ExerciseRepository
from app.features.nutrition.models import FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.shared.constants import SearchScope
from app.utils.date_utils import now_utc
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, build_exercise, build_food_item

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

type Catalog = Literal["food", "exercise"]


def _build_item(catalog: Catalog, name: str, creator_id: int | None) -> FoodItem | Exercise:
    if catalog == "food":
        return build_food_item(name=name, creator_id=creator_id)
    item = build_exercise(name=name, creator_id=creator_id or 1)
    item.creator_id = creator_id
    item.last_editor_id = creator_id
    return item


async def _seed_items(session: AsyncSession, catalog: Catalog, user_id: int, other_id: int) -> None:
    earlier = now_utc() - timedelta(days=1)
    source = _build_item(catalog, "雞（來源）", other_id)
    items = [
        _build_item(catalog, "自用雞", user_id),
        _build_item(catalog, "雞", user_id),
        _build_item(catalog, "雞胸", other_id),
        _build_item(catalog, "炸雞", None),
        source,
    ]
    for offset, item in enumerate(items):
        item.created_at = earlier + timedelta(hours=offset)
        item.updated_at = item.created_at
    session.add_all(items[1:])
    await session.flush()
    items[0].is_public = False
    items[0].parent_id = source.id
    session.add(items[0])
    await session.flush()


@pytest.mark.parametrize("catalog", ["food", "exercise"])
@pytest.mark.parametrize("sort_by", ["updated_at", "created_at"])
@pytest.mark.parametrize("order", ["asc", "desc"])
async def test_smart_search_given_newer_own_public_will_pin_private_before_paginating(
    catalog: Catalog,
    sort_by: str,
    order: Literal["asc", "desc"],
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    other = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _seed_items(session, catalog, owner.user_id, other.user_id)
        search = (
            FoodItemRepository(session).search_foods
            if catalog == "food"
            else ExerciseRepository(session).search_exercises
        )
        expected = ["自用雞", *(["炸雞", "雞胸", "雞"] if order == "desc" else ["雞", "雞胸", "炸雞"])]
        pages = []
        for page in range(1, len(expected) + 1):
            result = await search(
                owner.user_id, scope=SearchScope.SMART, sort_by=sort_by, order=order, page=page, per_page=1
            )
            assert result.total == len(expected)
            pages.extend(item.name for item in result.items)
        assert pages == expected


@pytest.mark.parametrize("catalog", ["food", "exercise"])
async def test_smart_search_given_mine_first_false_will_mix_private_and_public(
    catalog: Catalog,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    other = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _seed_items(session, catalog, owner.user_id, other.user_id)
        search = (
            FoodItemRepository(session).search_foods
            if catalog == "food"
            else ExerciseRepository(session).search_exercises
        )
        result = await search(owner.user_id, scope=SearchScope.SMART, mine_first=False)
        assert [item.name for item in result.items] == ["炸雞", "雞胸", "雞", "自用雞"]


@pytest.mark.parametrize("catalog", ["food", "exercise"])
async def test_smart_search_given_keyword_will_rank_public_relevance_after_private(
    catalog: Catalog,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    other = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _seed_items(session, catalog, owner.user_id, other.user_id)
        search = (
            FoodItemRepository(session).search_foods
            if catalog == "food"
            else ExerciseRepository(session).search_exercises
        )
        result = await search(owner.user_id, scope=SearchScope.SMART, keyword="雞")
        assert [item.name for item in result.items] == ["自用雞", "雞", "雞胸", "炸雞"]


@pytest.mark.parametrize("catalog", ["food", "exercise"])
@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        (SearchScope.ALL, ["雞", "自用雞", "雞（來源）", "雞胸", "炸雞"]),
        (SearchScope.MINE, ["雞", "自用雞"]),
        (SearchScope.PUBLIC, ["雞（來源）", "炸雞", "雞胸", "雞"]),
        (SearchScope.UNUSED_PUBLIC, ["炸雞", "雞胸", "雞"]),
    ],
)
async def test_other_scope_search_given_own_public_will_preserve_existing_order(
    catalog: Catalog,
    scope: SearchScope,
    expected: list[str],
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    owner = await api_user_factory.create()
    other = await api_user_factory.create()
    async with transactional_session_factory() as session:
        await _seed_items(session, catalog, owner.user_id, other.user_id)
        search = (
            FoodItemRepository(session).search_foods
            if catalog == "food"
            else ExerciseRepository(session).search_exercises
        )
        result = await search(owner.user_id, scope=scope)
        assert [item.name for item in result.items] == expected
