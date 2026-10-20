"""FoodItemRepository.list_recommendation_candidates 整合測試：來源限制與不隨資料量成長的查詢數。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.nutrition.models import FoodItem, FoodVendor
from app.features.nutrition.repositories import FoodItemRepository
from app.utils.date_utils import now_utc
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import (
    ApiUserFactory,
    build_food_category,
    build_food_item,
    build_food_vendor,
    build_food_vendor_item,
)

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _vendor(session: AsyncSession, *, is_active: bool = True, deleted: bool = False) -> FoodVendor:
    suffix = uuid4().hex[:8]
    vendor = build_food_vendor(code=f"v_{suffix}", name=f"廠商{suffix}", is_active=is_active)
    if deleted:
        vendor.deleted_at = now_utc()
    session.add(vendor)
    await session.flush()
    return vendor


async def _food(session: AsyncSession, name: str, vendors: list[FoodVendor], **kwargs: object) -> FoodItem:
    food = build_food_item(name=f"{name}{uuid4().hex[:6]}", **kwargs)  # type: ignore[arg-type]
    session.add(food)
    await session.flush()
    session.add_all([build_food_vendor_item(vendor_id=v.id, food_item_id=food.id) for v in vendors])
    await session.flush()
    return food


async def _candidate_ids(session: AsyncSession) -> list[int]:
    return [food.id for food in await FoodItemRepository(session).list_recommendation_candidates()]


async def test_list_candidates_given_mixed_catalog_will_only_return_public_roots_with_active_vendor(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    user = await api_user_factory.create()
    async with transactional_session_factory() as session:
        active = await _vendor(session)
        inactive = await _vendor(session, is_active=False)
        removed = await _vendor(session, deleted=True)
        good = await _food(session, "合格", [active])
        mixed = await _food(session, "停用加啟用", [inactive, active])
        rejected = [
            await _food(session, "僅停用廠商", [inactive]),
            await _food(session, "僅刪除廠商", [removed]),
            await _food(session, "無廠商", []),
            await _food(session, "私人", [active], is_public=False, creator_id=user.user_id),
            await _food(session, "Fork", [active], is_public=False, creator_id=user.user_id, parent_id=good.id),
        ]
        deleted_food = await _food(session, "已刪除食物", [active])
        deleted_food.deleted_at = now_utc()
        await session.flush()

        ids = set(await _candidate_ids(session))

        assert {good.id, mixed.id} <= ids
        assert ids.isdisjoint({food.id for food in rejected} | {deleted_food.id})


async def test_list_candidates_given_food_with_many_vendors_will_return_it_once(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        vendors = [await _vendor(session) for _ in range(3)]
        food = await _food(session, "多廠商", vendors)

        ids = await _candidate_ids(session)

        assert ids.count(food.id) == 1


async def test_list_candidates_given_results_will_be_sorted_by_food_id(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        vendor = await _vendor(session)
        for index in range(4):
            await _food(session, f"排序{index}", [vendor])

        ids = await _candidate_ids(session)

        assert ids == sorted(ids)


async def _count_queries(session: AsyncSession, vendor_count: int, food_count: int) -> int:
    vendors = [await _vendor(session) for _ in range(vendor_count)]
    category = build_food_category(code=f"c_{uuid4().hex[:8]}", name=f"分類{uuid4().hex[:8]}")
    session.add(category)
    await session.flush()
    for index in range(food_count):
        await _food(session, f"批量{index}", vendors, category_id=category.id)
    session.expire_all()
    statements: list[str] = []
    connection = session.sync_session.connection()

    def _record(*args: object) -> None:
        statements.append(str(args[2]))

    event.listen(connection, "before_cursor_execute", _record)
    try:
        foods = await FoodItemRepository(session).list_recommendation_candidates()
        for food in foods:  # 卡片會讀取的關聯；若未載入會因 lazy="raise" 失敗
            _ = (food.category_name, food.image_url, [v.name for v in food.vendors])
    finally:
        event.remove(connection, "before_cursor_execute", _record)
    return len(statements)


async def test_list_candidates_given_more_foods_will_not_increase_query_count(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as small_session:
        small = await _count_queries(small_session, vendor_count=1, food_count=2)
    async with transactional_session_factory() as large_session:
        large = await _count_queries(large_session, vendor_count=3, food_count=12)

    assert 1 <= small == large
    assert large <= 2
