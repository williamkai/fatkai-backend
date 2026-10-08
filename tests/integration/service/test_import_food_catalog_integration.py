"""ImportFoodCatalogUseCase 整合測試：預檢全有或全無、試跑、冪等與重新匯入規則。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.nutrition.models import DietLog, FoodItem, FoodVendorItem
from app.features.nutrition.repositories import FoodCategoryRepository, FoodItemRepository, FoodVendorRepository
from app.features.nutrition.schemas.food_import_schema import FoodImportRequest, FoodImportResult, FoodImportStatus
from app.features.nutrition.use_cases import ImportFoodCatalogUseCase
from app.features.nutrition.utils import fork_food_item
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import (
    ApiUserFactory,
    build_diet_log,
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


@dataclass(frozen=True, slots=True)
class ImportScenario:
    use_case: ImportFoodCatalogUseCase
    session: AsyncSession
    admin_id: int
    vendor_id: int
    vendor_code: str
    category_code: str


def _item(code: str, name: str, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "vendor_product_code": code,
        "manufacturer": "測試工廠",
        "name": name,
        "category_code": "",
        "serving_amount": 100,
        "serving_unit": "公克",
        "total_servings": 1,
        "calories": 200,
        "protein": 10,
        "fat": 5,
        "carbohydrates": 30,
    }
    return base | overrides


async def _build_scenario(session: AsyncSession, api_user_factory: ApiUserFactory) -> ImportScenario:
    suffix = uuid4().hex[:8]
    admin = await api_user_factory.create()
    vendor = build_food_vendor(code=f"v_{suffix}", name=f"測試廠商{suffix}")
    category = build_food_category(code=f"c_{suffix}", name=f"測試分類{suffix}")
    session.add_all([vendor, category])
    await session.flush()
    use_case = ImportFoodCatalogUseCase(
        session,
        FoodItemRepository(session),
        FoodVendorRepository(session),
        FoodCategoryRepository(session),
    )
    return ImportScenario(use_case, session, admin.user_id, vendor.id, vendor.code, category.code)


def _request(scenario: ImportScenario, items: list[dict[str, Any]], **options: Any) -> FoodImportRequest:
    filled = [item | {"category_code": item["category_code"] or scenario.category_code} for item in items]
    return FoodImportRequest.model_validate({"vendor_code": scenario.vendor_code, "items": filled, **options})


async def _count_vendor_foods(scenario: ImportScenario) -> int:
    stmt = select(func.count()).select_from(FoodVendorItem).where(FoodVendorItem.vendor_id == scenario.vendor_id)
    return int(await scenario.session.scalar(stmt) or 0)


async def _load_food(scenario: ImportScenario, code: str) -> FoodItem:
    stmt = (
        select(FoodItem)
        .join(FoodVendorItem, FoodVendorItem.food_item_id == FoodItem.id)
        .where(FoodVendorItem.vendor_id == scenario.vendor_id, FoodVendorItem.vendor_product_code == code)
    )
    return (await scenario.session.execute(stmt)).scalar_one()


async def _load_listing(scenario: ImportScenario, code: str) -> FoodVendorItem:
    stmt = select(FoodVendorItem).where(
        FoodVendorItem.vendor_id == scenario.vendor_id, FoodVendorItem.vendor_product_code == code
    )
    return (await scenario.session.execute(stmt)).scalar_one()


async def _create_other_vendor(scenario: ImportScenario) -> int:
    vendor = build_food_vendor(code=f"o_{uuid4().hex[:8]}", name=f"另一家{uuid4().hex[:8]}")
    scenario.session.add(vendor)
    await scenario.session.flush()
    return vendor.id


def _statuses(result: FoodImportResult) -> list[FoodImportStatus]:
    return [item.status for item in result.items]


async def test_execute_given_valid_items_will_create_public_roots_owned_by_admin(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)

        result = await s.use_case.execute(s.admin_id, _request(s, [_item("A1", "飯糰甲"), _item("A2", "飯糰乙")]))

        assert (result.created, result.failed, result.dry_run) == (2, 0, False)
        assert await _count_vendor_foods(s) == 2
        food = await _load_food(s, "A1")
        assert (food.is_public, food.parent_id, food.creator_id, food.last_editor_id) == (True, None, s.admin_id, None)
        assert food.calories == Decimal("200.0")
        assert all(item.food_item_id for item in result.items)


async def test_execute_given_dry_run_will_report_without_writing(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)

        result = await s.use_case.execute(s.admin_id, _request(s, [_item("A1", "飯糰甲")], dry_run=True))

        assert (result.dry_run, result.created) == (True, 1)
        assert await _count_vendor_foods(s) == 0


async def test_execute_given_one_invalid_item_will_write_nothing_and_report_every_problem(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        items = [_item("A1", "飯糰甲"), _item("A2", "飯糰乙", category_code="not_exist")]

        with pytest.raises(BusinessError) as caught:
            await s.use_case.execute(s.admin_id, _request(s, items))

        report = caught.value.data
        assert report["failed"] == 1
        assert [item["status"] for item in report["items"]] == ["created", "failed"]
        assert await _count_vendor_foods(s) == 0


async def test_execute_given_same_payload_twice_will_be_idempotent(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        request = _request(s, [_item("A1", "飯糰甲"), _item("A2", "飯糰乙")])

        await s.use_case.execute(s.admin_id, request)
        second = await s.use_case.execute(s.admin_id, request)

        assert _statuses(second) == [FoodImportStatus.SKIPPED, FoodImportStatus.SKIPPED]
        assert await _count_vendor_foods(s) == 2


async def test_execute_given_unknown_vendor_will_raise_not_found(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        request = _request(s, [_item("A1", "飯糰甲")]).model_copy(update={"vendor_code": "no_such_vendor"})

        with pytest.raises(NotFoundError):
            await s.use_case.execute(s.admin_id, request)


async def test_execute_given_update_will_refresh_untouched_item_but_keep_name_and_forks(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        await s.use_case.execute(s.admin_id, _request(s, [_item("A1", "飯糰甲")]))
        root = await _load_food(s, "A1")
        fork = await _create_fork(s, root)

        result = await s.use_case.execute(
            s.admin_id, _request(s, [_item("A1", "全家改名了", calories=250)], on_existing="update")
        )

        assert _statuses(result) == [FoodImportStatus.UPDATED]
        await session.refresh(root)
        await session.refresh(fork)
        assert (root.calories, root.name, root.last_editor_id) == (Decimal("250.0"), "飯糰甲", None)
        assert fork.calories == Decimal("200.0")


async def test_execute_given_human_edited_item_will_skip_unless_include_edited(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        await s.use_case.execute(s.admin_id, _request(s, [_item("A1", "飯糰甲")]))
        root = await _load_food(s, "A1")
        root.last_editor_id = s.admin_id
        await session.flush()
        changed = [_item("A1", "飯糰甲", calories=300)]

        skipped = await s.use_case.execute(s.admin_id, _request(s, changed, on_existing="update"))
        forced = await s.use_case.execute(s.admin_id, _request(s, changed, on_existing="update", include_edited=True))

        assert _statuses(skipped) == [FoodImportStatus.SKIPPED]
        assert _statuses(forced) == [FoodImportStatus.UPDATED]
        await session.refresh(root)
        assert (root.calories, root.last_editor_id) == (Decimal("300.0"), s.admin_id)


async def _create_fork(scenario: ImportScenario, root: FoodItem) -> FoodItem:
    fork = build_food_item(
        name=root.name,
        parent_id=root.id,
        is_public=False,
        creator_id=scenario.admin_id,
        last_editor_id=scenario.admin_id,
        calories=root.calories,
    )
    scenario.session.add(fork)
    await scenario.session.flush()
    return fork


async def test_execute_given_link_to_existing_food_will_add_listing_without_creating_food(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        other_vendor_id = await _create_other_vendor(s)
        existing = build_food_item(name="統一無加糖高纖豆漿", creator_id=s.admin_id, calories=Decimal("120.0"))
        session.add(existing)
        await session.flush()
        session.add(build_food_vendor_item(vendor_id=other_vendor_id, food_item_id=existing.id))
        await session.flush()
        food_count = await session.scalar(select(func.count()).select_from(FoodItem))
        item = _item("SOY1", "名字不同也無妨", link_to_food_item_id=existing.id, calories=999)

        result = await s.use_case.execute(s.admin_id, _request(s, [item]))

        assert (result.linked, result.created) == (1, 0)
        assert result.items[0].food_item_id == existing.id
        assert await session.scalar(select(func.count()).select_from(FoodItem)) == food_count
        await session.refresh(existing)
        assert (existing.name, existing.calories) == ("統一無加糖高纖豆漿", Decimal("120.0"))
        listing = await _load_listing(s, "SOY1")
        assert listing.food_item_id == existing.id


async def test_execute_given_link_to_missing_food_will_write_nothing(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        items = [_item("A1", "飯糰甲"), _item("A2", "飯糰乙", link_to_food_item_id=999_999_999)]

        with pytest.raises(BusinessError) as caught:
            await s.use_case.execute(s.admin_id, _request(s, items))

        assert [item["status"] for item in caught.value.data["items"]] == ["created", "failed"]
        assert await _count_vendor_foods(s) == 0


async def test_execute_given_same_name_under_other_vendor_will_fail_unless_linked(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        other_vendor_id = await _create_other_vendor(s)
        existing = build_food_item(name="同名商品", creator_id=s.admin_id)
        session.add(existing)
        await session.flush()
        session.add(build_food_vendor_item(vendor_id=other_vendor_id, food_item_id=existing.id))
        await session.flush()

        with pytest.raises(BusinessError) as caught:
            await s.use_case.execute(s.admin_id, _request(s, [_item("N1", "同名商品")]))

        assert "link_to_food_item_id" in caught.value.data["items"][0]["reason"]
        assert await _count_vendor_foods(s) == 0


async def test_execute_given_link_to_food_with_codeless_listing_will_adopt_code_and_stay_idempotent(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        manual = build_food_item(name="手動建立的飯糰", creator_id=s.admin_id, last_editor_id=s.admin_id)
        session.add(manual)
        await session.flush()
        session.add(build_food_vendor_item(vendor_id=s.vendor_id, food_item_id=manual.id))
        await session.flush()
        request = _request(s, [_item("ADOPT1", "全家正式名稱", link_to_food_item_id=manual.id)])

        first = await s.use_case.execute(s.admin_id, request)
        second = await s.use_case.execute(s.admin_id, request)

        assert (first.linked, first.created) == (1, 0)
        assert _statuses(second) == [FoodImportStatus.SKIPPED]
        listing = await _load_listing(s, "ADOPT1")
        assert listing.food_item_id == manual.id
        assert await _count_vendor_foods(s) == 1
        await session.refresh(manual)
        assert manual.name == "手動建立的飯糰"


async def test_execute_given_link_with_update_and_include_edited_will_overwrite_nutrition_but_keep_name(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        manual = build_food_item(
            name="我自己取的名字", creator_id=s.admin_id, last_editor_id=s.admin_id, calories=Decimal("500.0")
        )
        session.add(manual)
        await session.flush()
        session.add(build_food_vendor_item(vendor_id=s.vendor_id, food_item_id=manual.id))
        await session.flush()
        item = _item("UPD1", "全家的名字", link_to_food_item_id=manual.id, calories=320)

        result = await s.use_case.execute(s.admin_id, _request(s, [item], on_existing="update", include_edited=True))

        assert (result.linked, result.failed) == (1, 0)
        await session.refresh(manual)
        assert (manual.name, manual.calories) == ("我自己取的名字", Decimal("320.0"))
        assert (await _load_listing(s, "UPD1")).food_item_id == manual.id


async def test_execute_given_same_code_twice_across_foods_will_be_rejected_by_unique_identity(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        await s.use_case.execute(s.admin_id, _request(s, [_item("DUP", "第一個")]))

        second = await s.use_case.execute(s.admin_id, _request(s, [_item("DUP", "第二個", manufacturer="別家")]))

        assert _statuses(second) == [FoodImportStatus.SKIPPED]
        assert await _count_vendor_foods(s) == 1


async def _arrange_adopted_food_with_fork(s: ImportScenario) -> tuple[FoodItem, FoodItem, DietLog]:
    """你手動建立的食物（熱量 500）、你自己的 Fork（尚未調整）與一筆用該 Fork 記下的飲食紀錄。"""
    root = build_food_item(
        name="我的鮪魚飯糰", creator_id=s.admin_id, last_editor_id=s.admin_id, calories=Decimal("500.0")
    )
    s.session.add(root)
    await s.session.flush()
    s.session.add(build_food_vendor_item(vendor_id=s.vendor_id, food_item_id=root.id))
    fork = build_food_item(
        name=root.name,
        parent_id=root.id,
        is_public=False,
        creator_id=s.admin_id,
        last_editor_id=s.admin_id,
        calories=Decimal("500.0"),
    )
    s.session.add(fork)
    await s.session.flush()
    log = build_diet_log(user_id=s.admin_id, food_item_id=fork.id, name=fork.name, calories=Decimal("500.0"))
    s.session.add(log)
    await s.session.flush()
    return root, fork, log


async def test_execute_given_update_forks_will_update_untouched_fork_but_never_the_diet_log_snapshot(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        root, fork, log = await _arrange_adopted_food_with_fork(s)
        item = _item("FK1", "全家的名字", link_to_food_item_id=root.id, calories=320)

        result = await s.use_case.execute(
            s.admin_id, _request(s, [item], on_existing="update", include_edited=True, update_forks=True)
        )

        assert (result.linked, result.forks_updated) == (1, 1)
        for entity in (root, fork, log):
            await session.refresh(entity)
        assert (root.calories, fork.calories) == (Decimal("320.0"), Decimal("320.0"))
        assert (fork.name, log.logged_calories, log.snapshot_food_name) == (
            "我的鮪魚飯糰",
            Decimal("500.0"),
            "我的鮪魚飯糰",
        )


async def test_execute_given_customized_fork_field_will_keep_the_users_own_value(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        root, fork, _ = await _arrange_adopted_food_with_fork(s)
        fork.calories = Decimal("480.0")
        await session.flush()
        item = _item("FK2", "全家的名字", link_to_food_item_id=root.id, calories=320, protein=9)

        await s.use_case.execute(
            s.admin_id, _request(s, [item], on_existing="update", include_edited=True, update_forks=True)
        )

        await session.refresh(fork)
        assert (fork.calories, fork.protein) == (Decimal("480.0"), Decimal("9.00"))


async def test_execute_given_no_update_forks_flag_will_leave_forks_untouched(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        root, fork, _ = await _arrange_adopted_food_with_fork(s)
        item = _item("FK3", "全家的名字", link_to_food_item_id=root.id, calories=320)

        result = await s.use_case.execute(s.admin_id, _request(s, [item], on_existing="update", include_edited=True))

        await session.refresh(fork)
        assert (result.forks_updated, fork.calories) == (0, Decimal("500.0"))


async def test_execute_given_dry_run_with_update_forks_will_report_count_without_writing(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        root, fork, _ = await _arrange_adopted_food_with_fork(s)
        item = _item("FK4", "全家的名字", link_to_food_item_id=root.id, calories=320)

        result = await s.use_case.execute(
            s.admin_id,
            _request(s, [item], on_existing="update", include_edited=True, update_forks=True, dry_run=True),
        )

        await session.refresh(fork)
        assert (result.forks_updated, fork.calories) == (1, Decimal("500.0"))


async def test_execute_given_link_without_nutrition_changes_will_still_advance_food_updated_at(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        other_vendor_id = await _create_other_vendor(s)
        existing = build_food_item(name="只新增廠商關聯", creator_id=s.admin_id)
        session.add(existing)
        await session.flush()
        session.add(build_food_vendor_item(vendor_id=other_vendor_id, food_item_id=existing.id))
        await session.flush()
        before = existing.updated_at

        await s.use_case.execute(
            s.admin_id, _request(s, [_item("TCH1", "名字不重要", link_to_food_item_id=existing.id)])
        )

        await session.refresh(existing)
        assert existing.updated_at > before


async def test_fork_given_imported_food_with_vendor_code_will_copy_vendor_without_code(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        await s.use_case.execute(s.admin_id, _request(s, [_item("FORK1", "可被 Fork 的飯糰")]))
        root = await _load_food(s, "FORK1")
        eater = await api_user_factory.create()

        fork = await fork_food_item(session, FoodItemRepository(session), root.id, eater.user_id)

        listings = (
            (await session.execute(select(FoodVendorItem).where(FoodVendorItem.food_item_id == fork.id)))
            .scalars()
            .all()
        )
        assert [(link.vendor_id, link.vendor_product_code) for link in listings] == [(s.vendor_id, None)]
        assert (await _load_listing(s, "FORK1")).food_item_id == root.id


async def test_execute_given_update_brand_will_rename_set_brand_and_let_untouched_fork_follow(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        root, fork, log = await _arrange_adopted_food_with_fork(s)
        item = _item("BR1", "鮪魚飯糰", brand="測試品牌", link_to_food_item_id=root.id)
        options: dict[str, Any] = {
            "on_existing": "update",
            "include_edited": True,
            "update_forks": True,
            "update_brand": True,
        }

        first = await s.use_case.execute(s.admin_id, _request(s, [item], **options))
        for entity in (root, fork, log):
            await session.refresh(entity)

        assert (first.linked, first.forks_updated) == (1, 1)
        assert [(root.name, root.brand), (fork.name, fork.brand)] == [("鮪魚飯糰", "測試品牌")] * 2
        assert log.snapshot_food_name == "我的鮪魚飯糰"
        second = await s.use_case.execute(
            s.admin_id, _request(s, [item.copy() | {"link_to_food_item_id": None}], **options)
        )
        assert (second.updated, second.skipped, second.failed) == (0, 1, 0)


async def test_execute_given_update_brand_clashing_with_other_food_will_fail_and_write_nothing(
    api_user_factory: ApiUserFactory, transactional_session_factory: AsyncSessionFactory
) -> None:
    async with transactional_session_factory() as session:
        s = await _build_scenario(session, api_user_factory)
        root, _, _ = await _arrange_adopted_food_with_fork(s)
        session.add(build_food_item(name="鮪魚飯糰", brand="測試品牌", creator_id=s.admin_id))
        await session.flush()
        item = _item("BR2", "鮪魚飯糰", brand="測試品牌", link_to_food_item_id=root.id)

        with pytest.raises(BusinessError):
            await s.use_case.execute(
                s.admin_id,
                _request(s, [item], on_existing="update", include_edited=True, update_brand=True),
            )

        await session.refresh(root)
        assert (root.name, root.brand) == ("我的鮪魚飯糰", None)
