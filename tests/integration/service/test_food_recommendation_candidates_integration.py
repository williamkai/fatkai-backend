"""FoodItemRepository.list_recommendation_candidates 整合測試：來源限制與不隨資料量成長的查詢數。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.nutrition.models import FoodItem, FoodVendor
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.repositories.food_item_repo import RecommendationCandidateFilter
from app.shared.constants import VendorChannel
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


async def _vendor(
    session: AsyncSession,
    *,
    is_active: bool = True,
    deleted: bool = False,
    channel: VendorChannel = VendorChannel.CONVENIENCE_STORE,
) -> FoodVendor:
    suffix = uuid4().hex[:8]
    vendor = build_food_vendor(code=f"v_{suffix}", name=f"廠商{suffix}", channel=channel, is_active=is_active)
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


async def _filtered_ids(session: AsyncSession, **kwargs: object) -> set[int]:
    foods = await FoodItemRepository(session).list_recommendation_candidates(RecommendationCandidateFilter(**kwargs))  # type: ignore[arg-type]
    return {food.id for food in foods}


async def _category(session: AsyncSession) -> int:
    category = build_food_category(code=f"c_{uuid4().hex[:8]}", name=f"分類{uuid4().hex[:8]}")
    session.add(category)
    await session.flush()
    return category.id


async def test_list_candidates_given_include_and_exclude_category_will_filter_by_category(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        vendor = await _vendor(session)
        cat_a, cat_b = await _category(session), await _category(session)
        in_a = await _food(session, "甲類", [vendor], category_id=cat_a)
        in_b = await _food(session, "乙類", [vendor], category_id=cat_b)
        no_cat = await _food(session, "無分類", [vendor])

        included = await _filtered_ids(session, include_category_ids=frozenset({cat_a}))
        excluded = await _filtered_ids(session, exclude_category_ids=frozenset({cat_a}))

        assert in_a.id in included and {in_b.id, no_cat.id}.isdisjoint(included)
        assert in_a.id not in excluded and {in_b.id, no_cat.id} <= excluded  # NULL 分類不屬於被排除分類


async def test_list_candidates_given_vendor_filter_will_only_return_foods_sold_by_that_vendor(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        target, other = await _vendor(session), await _vendor(session)
        only_target = await _food(session, "只在目標", [target])
        both = await _food(session, "兩家都有", [target, other])
        only_other = await _food(session, "只在他家", [other])

        included = await _filtered_ids(session, vendor_ids=frozenset({target.id}))
        excluded = await _filtered_ids(session, exclude_vendor_ids=frozenset({target.id}))

        assert {only_target.id, both.id} <= included and only_other.id not in included
        assert only_other.id in excluded and {only_target.id, both.id}.isdisjoint(excluded)


async def test_list_candidates_given_channel_filter_will_include_and_exclude_by_vendor_channel(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        store = await _vendor(session, channel=VendorChannel.CONVENIENCE_STORE)
        market = await _vendor(session, channel=VendorChannel.SUPERMARKET)
        in_store = await _food(session, "超商", [store])
        in_market = await _food(session, "超市", [market])
        in_both = await _food(session, "兩通路", [store, market])

        included = await _filtered_ids(session, channels=frozenset({VendorChannel.CONVENIENCE_STORE.value}))
        excluded = await _filtered_ids(session, exclude_channels=frozenset({VendorChannel.CONVENIENCE_STORE.value}))

        assert {in_store.id, in_both.id} <= included and in_market.id not in included
        assert in_market.id in excluded and {in_store.id, in_both.id}.isdisjoint(excluded)


async def test_list_candidates_given_vendor_filter_will_require_same_link_to_be_active(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """指定 Vendor 的那條關聯本身必須啟用：目標廠商停用、另有他家啟用時不得通過（不可用兩個獨立 EXISTS）。"""
    async with transactional_session_factory() as session:
        stale_target = await _vendor(session, is_active=False)
        active_other = await _vendor(session)
        stale_market = await _vendor(session, channel=VendorChannel.SUPERMARKET, is_active=False)
        food = await _food(session, "目標已停用", [stale_target, active_other])
        market_food = await _food(session, "超市已停用", [stale_market, active_other])

        by_vendor = await _filtered_ids(session, vendor_ids=frozenset({stale_target.id}))
        by_channel = await _filtered_ids(session, channels=frozenset({VendorChannel.SUPERMARKET.value}))

        assert food.id not in by_vendor
        assert market_food.id not in by_channel


async def test_list_candidates_given_exclude_allergens_will_drop_declared_and_unknown_but_keep_declared_free(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        vendor = await _vendor(session)
        has_peanut = await _food(session, "含花生", [vendor], allergens=["peanut", "milk"])
        has_other = await _food(session, "含牛奶", [vendor], allergens=["milk"])
        free = await _food(session, "宣告不含", [vendor], allergens=[])
        unknown = await _food(session, "未知", [vendor], allergens=None)

        safe = await _filtered_ids(session, exclude_allergens=frozenset({"peanut"}))
        no_exclusion = await _filtered_ids(session)

        assert {has_other.id, free.id} <= safe
        assert {has_peanut.id, unknown.id}.isdisjoint(safe)
        assert {has_peanut.id, has_other.id, free.id, unknown.id} <= no_exclusion  # 沒排除過敏原不受 NULL 規則影響


async def test_count_allergen_unknown_excluded_given_filters_will_count_only_null_foods_passing_other_filters(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        target, other = await _vendor(session), await _vendor(session)
        await _food(session, "未知甲", [target], allergens=None)
        await _food(session, "未知乙", [target], allergens=None)
        await _food(session, "未知但他家", [other], allergens=None)
        await _food(session, "含花生", [target], allergens=["peanut"])
        await _food(session, "宣告不含", [target], allergens=[])
        repo = FoodItemRepository(session)

        counted = await repo.count_allergen_unknown_excluded(
            RecommendationCandidateFilter(vendor_ids=frozenset({target.id}), exclude_allergens=frozenset({"peanut"}))
        )
        no_allergen_filter = await repo.count_allergen_unknown_excluded(
            RecommendationCandidateFilter(vendor_ids=frozenset({target.id}))
        )

        assert counted == 2
        assert no_allergen_filter == 0


async def test_list_candidates_given_all_filters_will_not_increase_query_count(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async def count(session: AsyncSession, food_count: int) -> int:
        vendor = await _vendor(session)
        vendor_id = vendor.id  # expire_all 之後不可再讀 ORM 屬性
        for index in range(food_count):
            await _food(session, f"篩選批量{index}", [vendor], allergens=None if index % 2 else [])
        session.expire_all()
        statements: list[str] = []
        connection = session.sync_session.connection()

        def _record(*args: object) -> None:
            statements.append(str(args[2]))

        event.listen(connection, "before_cursor_execute", _record)
        try:
            repo = FoodItemRepository(session)
            criteria = RecommendationCandidateFilter(
                vendor_ids=frozenset({vendor_id}),
                exclude_channels=frozenset({VendorChannel.SUPERMARKET.value}),
                exclude_allergens=frozenset({"peanut"}),
            )
            for food in await repo.list_recommendation_candidates(criteria):
                _ = (food.category_name, food.image_url, [v.name for v in food.vendors])
            await repo.count_allergen_unknown_excluded(criteria)
        finally:
            event.remove(connection, "before_cursor_execute", _record)
        return len(statements)

    async with transactional_session_factory() as small_session:
        small = await count(small_session, 2)
    async with transactional_session_factory() as large_session:
        large = await count(large_session, 12)

    assert small == large
    assert large <= 3


async def test_list_candidates_given_multiple_exclude_allergens_will_drop_every_food_declaring_any_of_them(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        vendor = await _vendor(session)
        peanut = await _food(session, "含花生", [vendor], allergens=["peanut"])
        milk = await _food(session, "含牛奶", [vendor], allergens=["milk"])
        egg_only = await _food(session, "含蛋", [vendor], allergens=["egg"])
        both = await _food(session, "花生加牛奶", [vendor], allergens=["peanut", "milk"])
        free = await _food(session, "宣告不含", [vendor], allergens=[])
        await _food(session, "未知", [vendor], allergens=None)

        safe = await _filtered_ids(session, exclude_allergens=frozenset({"peanut", "milk"}))
        reversed_filter = await _filtered_ids(session, exclude_allergens=frozenset({"milk", "peanut"}))
        three = await _filtered_ids(session, exclude_allergens=frozenset({"peanut", "milk", "egg"}))

        mine = {peanut.id, milk.id, egg_only.id, both.id, free.id}
        assert safe & mine == {egg_only.id, free.id}
        assert reversed_filter & mine == safe & mine
        assert three & mine == {free.id}


async def test_count_allergen_unknown_excluded_given_food_with_many_matching_vendors_will_count_it_once(
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        first, second = await _vendor(session), await _vendor(session)
        await _food(session, "未知多廠商", [first, second], allergens=None)
        await _food(session, "未知單廠商", [first], allergens=None)
        repo = FoodItemRepository(session)

        by_vendors = await repo.count_allergen_unknown_excluded(
            RecommendationCandidateFilter(
                vendor_ids=frozenset({first.id, second.id}), exclude_allergens=frozenset({"peanut"})
            )
        )
        by_channel = await repo.count_allergen_unknown_excluded(
            RecommendationCandidateFilter(
                channels=frozenset({VendorChannel.CONVENIENCE_STORE.value}), exclude_allergens=frozenset({"peanut"})
            )
        )

        assert by_vendors == 2
        assert by_channel == 2
