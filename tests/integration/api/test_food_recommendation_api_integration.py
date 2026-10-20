from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.features.nutrition.use_cases import recommend_food as recommend_food_module
from app.shared.constants import ModuleCode, VendorChannel
from tests.support.api_client import async_cookie_login, async_login, auth_headers
from tests.utility.factory import ApiUserFactory, FoodCatalogFactory

_URL = f"{settings.API_V1_STR}/food-recommendations"
_MODULES = f"{settings.API_V1_STR}/admin/modules/"
_BODY: dict[str, object] = {
    "nutrient_ranges": {"calories": {"min": 400, "max": 700}, "protein": {"min": 30}},
    "templates": [{"slots": [{}]}],
}

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_recommend_given_user_without_module_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_LIB, ModuleCode.DIET_LOG}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json=_BODY)

    assert response.status_code == 403
    assert response.json()["message"] == "您沒有 FOOD_RECOMMENDATION 模組的權限"


async def _headers(async_client: AsyncClient, api_user_factory: ApiUserFactory) -> dict[str, str]:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    return auth_headers(await async_login(async_client, credentials))


async def test_recommend_given_real_catalog_will_return_in_range_bundle_with_package_values(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    stale_vendor = await food_catalog_factory.create_vendor(is_active=False)
    best = await food_catalog_factory.create_food(
        name="最佳", vendor_ids=[vendor], calories="100.0", protein="10.00", total_servings="1.50"
    )  # 整包 150.0 kcal、15.00 g
    await food_catalog_factory.create_food(name="次佳", vendor_ids=[vendor], calories="180.0", protein="10.00")
    await food_catalog_factory.create_food(name="較差", vendor_ids=[vendor], calories="199.0", protein="10.00")
    over = await food_catalog_factory.create_food(name="超標", vendor_ids=[vendor], calories="300.0", protein="10.00")
    no_vendor = await food_catalog_factory.create_food(name="停用廠商", vendor_ids=[stale_vendor], calories="150.0")
    private = await food_catalog_factory.create_food(
        name="私人", vendor_ids=[vendor], calories="150.0", is_public=False
    )
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {"calories": {"min": 100, "max": 200}}, "seed": 1}

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"seed", "bundles", "pools", "warnings"}
    # Pool：合格食物 + 次佳 + 較差 都在；單品超 max 的「超標」、無啟用廠商、私人食物都不在
    assert [(p["template_index"], p["slot_index"]) for p in data["pools"]] == [(0, 0)]
    assert {c["food_id"] for c in data["pools"][0]["items"]} == {best, best + 1, best + 2}
    assert set(data["pools"][0]["items"][0]) == set(data["bundles"][0]["items"][0])
    assert len(data["bundles"]) == 1  # 3 個合格 → 帶寬 1
    bundle = data["bundles"][0]
    assert set(bundle) == {"template_index", "items", "totals"}
    card = bundle["items"][0]
    assert card["food_id"] == best
    assert {over, no_vendor, private}.isdisjoint({card["food_id"]})
    assert card["package_nutrition"]["calories"] == 150.0
    assert card["package_nutrition"]["protein"] == 15.0
    assert card["serving_nutrition"]["calories"] == 100.0
    assert card["total_servings"] == 1.5
    assert bundle["totals"] == card["package_nutrition"]
    assert 100 <= bundle["totals"]["calories"] <= 200
    assert data["warnings"] and "1 組" in data["warnings"][0]


async def test_recommend_given_no_food_in_range_will_return_empty_bundles_with_warning(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    await food_catalog_factory.create_food(name="太低", vendor_ids=[vendor], calories="10.0")
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {"calories": {"min": 500}}}

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    assert response.json()["data"]["bundles"] == []
    assert response.json()["data"]["warnings"]


async def test_recommend_given_omitted_seed_will_reproduce_same_bundles_with_returned_seed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(20):
        await food_catalog_factory.create_food(name=f"批量{index}", vendor_ids=[vendor], calories=f"{100 + index}.0")
    body: dict[str, object] = {"templates": [{"slots": [{}]}], "bundle_count": 2}

    first = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]
    replay = (await async_client.post(_URL, headers=headers, json={**body, "seed": first["seed"]})).json()["data"]

    assert len(first["bundles"]) == 2
    assert replay["seed"] == first["seed"]
    assert replay["bundles"] == first["bundles"]


async def test_recommend_given_multi_slot_templates_will_fill_each_slot_from_its_category_and_label_templates(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    staple_cat, drink_cat = await food_catalog_factory.create_category(), await food_catalog_factory.create_category()
    staples = {}
    for name, calories in (("飯糰小", "100.0"), ("飯糰中", "200.0"), ("飯糰大", "300.0")):
        staples[name] = await food_catalog_factory.create_food(
            name=name, vendor_ids=[vendor], category_id=staple_cat, calories=calories
        )
    drinks = {}
    for name, calories in (("茶", "10.0"), ("豆漿", "20.0"), ("牛奶", "30.0")):
        drinks[name] = await food_catalog_factory.create_food(
            name=name, vendor_ids=[vendor], category_id=drink_cat, calories=calories
        )
    body = {
        "templates": [
            {"slots": [{"category_ids": [staple_cat]}, {"category_ids": [drink_cat]}]},  # 唯一最佳：飯糰大 + 豆漿 = 320
            {"slots": [{"category_ids": [drink_cat]}]},  # 飲料單品都不到 310，無合格
            {"slots": [{"category_ids": [staple_cat]}]},  # 飯糰單品最大 300，也不到 310，無合格
        ],
        "nutrient_ranges": {"calories": {"min": 310, "max": 330}},
        "bundle_count": 5,
        "seed": 1,
    }

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()["data"]
    assert [b["template_index"] for b in data["bundles"]] == [0]
    bundle = data["bundles"][0]
    assert [card["food_id"] for card in bundle["items"]] == [staples["飯糰大"], drinks["豆漿"]]
    assert [card["category_id"] for card in bundle["items"]] == [staple_cat, drink_cat]
    assert bundle["totals"]["calories"] == 320.0
    # Template 0 候選帶只有 1 組（要求 5 組）、Template 1／2 沒有任何合格搭配，各自帶前綴
    assert sorted(w.split("：")[0] for w in data["warnings"]) == ["Template 0", "Template 1", "Template 2"]


async def test_recommend_given_multiple_templates_will_generate_bundle_count_for_each_and_cap_food_reuse(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(12):
        await food_catalog_factory.create_food(name=f"食物{index}", vendor_ids=[vendor], calories=f"{50 + index}.0")
    body = {"templates": [{"slots": [{}]}, {"slots": [{}, {}, {}]}], "bundle_count": 3, "seed": 5}

    first = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]
    replay = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]

    assert replay["bundles"] == first["bundles"]
    per_template = {i: [b for b in first["bundles"] if b["template_index"] == i] for i in (0, 1)}
    assert [len(per_template[0]), len(per_template[1])] == [3, 3]
    triple_foods = [card["food_id"] for b in per_template[1] for card in b["items"]]
    assert all(triple_foods.count(food_id) <= 2 for food_id in set(triple_foods))
    assert all(len({card["food_id"] for card in b["items"]}) == 3 for b in per_template[1])


async def test_recommend_given_same_category_in_both_slots_will_not_repeat_food_within_a_bundle(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    category = await food_catalog_factory.create_category()
    only = await food_catalog_factory.create_food(name="獨一份", vendor_ids=[vendor], category_id=category)
    body = {"templates": [{"slots": [{"category_ids": [category]}, {"category_ids": [category]}]}], "seed": 1}

    data = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]

    assert only > 0
    assert data["bundles"] == []  # 同組不可重複放同一食物，唯一的食物湊不出兩個 Slot
    assert data["warnings"]


async def _recommend(
    async_client: AsyncClient, headers: dict[str, str], filters: dict[str, object], **extra: object
) -> tuple[set[int], list[str]]:
    """回傳推薦到的食物 ID 與 warnings；候選帶只取前 30%，所以篩選斷言都安排成單一存活者。"""
    body = {"templates": [{"slots": [{}]}], "filters": filters, "bundle_count": 10, "seed": 1, **extra}
    response = await async_client.post(_URL, headers=headers, json=body)
    assert response.status_code == 200
    data = response.json()["data"]
    return {bundle["items"][0]["food_id"] for bundle in data["bundles"]}, data["warnings"]


async def test_recommend_given_vendor_and_channel_filters_will_only_return_matching_foods(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    store = await food_catalog_factory.create_vendor(channel=VendorChannel.CONVENIENCE_STORE)
    market = await food_catalog_factory.create_vendor(channel=VendorChannel.SUPERMARKET)
    in_store = await food_catalog_factory.create_food(name="超商品", vendor_ids=[store])
    in_market = await food_catalog_factory.create_food(name="超市品", vendor_ids=[market])

    assert (await _recommend(async_client, headers, {"vendor_ids": [store]}))[0] == {in_store}
    assert (await _recommend(async_client, headers, {"channels": ["supermarket"]}))[0] == {in_market}
    assert (await _recommend(async_client, headers, {"exclude_vendor_ids": [store]}))[0] == {in_market}
    assert (await _recommend(async_client, headers, {"exclude_channels": ["convenience_store"]}))[0] == {in_market}


async def test_recommend_given_category_filters_and_slot_categories_will_filter_foods(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    cat_a, cat_b = await food_catalog_factory.create_category(), await food_catalog_factory.create_category()
    in_a = await food_catalog_factory.create_food(name="甲", vendor_ids=[vendor], category_id=cat_a)
    in_b = await food_catalog_factory.create_food(name="乙", vendor_ids=[vendor], category_id=cat_b)
    slot_templates = [{"slots": [{"category_ids": [cat_b]}]}]

    assert (await _recommend(async_client, headers, {"category_ids": [cat_a]}))[0] == {in_a}
    assert (await _recommend(async_client, headers, {"exclude_category_ids": [cat_a]}))[0] == {in_b}
    assert (await _recommend(async_client, headers, {}, templates=slot_templates))[0] == {in_b}
    assert (await _recommend(async_client, headers, {"category_ids": [cat_a]}, templates=slot_templates))[0] == set()


async def test_recommend_given_exclude_allergens_will_drop_declared_and_unknown_and_warn_with_count(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    peanut = await food_catalog_factory.create_food(name="含花生", vendor_ids=[vendor], allergens=["peanut"])
    free = await food_catalog_factory.create_food(name="不含", vendor_ids=[vendor], allergens=[])
    milk = await food_catalog_factory.create_food(name="含牛奶", vendor_ids=[vendor], allergens=["milk"])
    unknown = [
        await food_catalog_factory.create_food(name=f"未知{index}", vendor_ids=[vendor], allergens=None)
        for index in range(2)
    ]

    only_free, warnings = await _recommend(async_client, headers, {"exclude_allergens": ["peanut", "milk"]})
    no_peanut, _ = await _recommend(async_client, headers, {"exclude_allergens": ["peanut"]})
    everything, plain_warnings = await _recommend(async_client, headers, {})

    assert only_free == {free}
    assert any("2" in w and "過敏原" in w for w in warnings)
    assert no_peanut and no_peanut <= {free, milk}
    assert everything <= {peanut, free, milk, *unknown}
    assert all("過敏原" not in w for w in plain_warnings)  # 沒排除過敏原不受 NULL 規則影響


async def test_recommend_given_too_many_requests_will_return_429(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))
    limit = settings.RATE_LIMIT.food_recommendation_times

    responses = [await async_client.post(_URL, headers=headers, json=_BODY) for _ in range(limit + 1)]

    assert [response.status_code for response in responses[:limit]] == [200] * limit
    assert responses[-1].status_code == 429
    assert responses[-1].json()["code"] == "RATE_LIMIT_EXCEEDED"


async def test_recommend_given_module_globally_disabled_will_return_503_until_reenabled(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    user_headers = auth_headers(await async_login(async_client, credentials))
    admin_headers = auth_headers(
        await async_cookie_login(
            async_client,
            username=settings.PROJECT.init_admin.username,
            password=settings.PROJECT.init_admin.password.get_secret_value(),
        )
    )
    modules = (await async_client.get(_MODULES, headers=admin_headers)).json()["data"]
    module = next(item for item in modules if item["code"] == ModuleCode.FOOD_RECOMMENDATION.value)

    await async_client.patch(f"{_MODULES}{module['id']}", headers=admin_headers, json={"is_active": False})
    blocked = await async_client.post(_URL, headers=user_headers, json=_BODY)
    await async_client.patch(f"{_MODULES}{module['id']}", headers=admin_headers, json={"is_active": True})
    restored = await async_client.post(_URL, headers=user_headers, json=_BODY)

    assert blocked.status_code == 503
    assert blocked.json()["code"] == "MODULE_UNAVAILABLE"
    assert restored.status_code == 200


async def test_module_catalog_given_bootstrap_will_contain_food_recommendation_without_admin_role(
    async_client: AsyncClient,
) -> None:
    admin_headers = auth_headers(
        await async_cookie_login(
            async_client,
            username=settings.PROJECT.init_admin.username,
            password=settings.PROJECT.init_admin.password.get_secret_value(),
        )
    )

    modules = (await async_client.get(_MODULES, headers=admin_headers)).json()["data"]

    codes = {item["code"] for item in modules}
    assert ModuleCode.FOOD_RECOMMENDATION.value in codes


async def test_recommend_given_omitted_seed_will_return_generated_seed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json={"templates": [{"slots": [{}]}]})

    assert response.status_code == 200
    assert response.json()["data"]["seed"] >= 0


async def test_recommend_given_seed_will_echo_seed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json={**_BODY, "seed": 12345})

    assert response.json()["data"]["seed"] == 12345


@pytest.mark.parametrize(
    "body",
    [
        None,
        {"templates": []},
        {"templates": [{"slots": [{}] * 4}]},
        {"templates": [{"slots": [{}]}] * 4},
        {"templates": [{"slots": [{}]}], "nutrient_ranges": {"fat": {"min": 10, "max": 5}}},
        {"templates": [{"slots": [{}]}], "bundle_count": 11},
        {"templates": [{"slots": [{}]}], "pool_size": 51},
    ],
)
async def test_recommend_given_invalid_request_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    body: dict[str, object] | None,
) -> None:
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.FOOD_RECOMMENDATION}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 422


async def test_recommend_given_multiple_exclude_allergens_will_not_leak_any_declared_food(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    """候選只有含各自過敏原者：任一過敏原被漏掉，漏網者會是唯一候選而必定被推薦。"""
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    await food_catalog_factory.create_food(name="含花生", vendor_ids=[vendor], allergens=["peanut"])
    await food_catalog_factory.create_food(name="含牛奶", vendor_ids=[vendor], allergens=["milk"])
    await food_catalog_factory.create_food(name="含蛋", vendor_ids=[vendor], allergens=["egg", "peanut"])

    for order in (["peanut", "milk", "egg"], ["egg", "milk", "peanut"], ["milk", "peanut"]):
        ids, warnings = await _recommend(async_client, headers, {"exclude_allergens": order})
        assert ids == set(), order
        assert warnings


async def test_recommend_given_node_cap_hit_will_return_200_with_found_bundles_and_truncation_warning(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(6):
        await food_catalog_factory.create_food(name=f"食物{index}", vendor_ids=[vendor], calories=f"{100 + index}.0")
    monkeypatch.setattr(recommend_food_module, "RECOMMEND_MAX_NODES", 12)
    body = {
        "templates": [{"slots": [{}, {}, {}]}],
        "nutrient_ranges": {"calories": {"min": 300, "max": 330}},
        "bundle_count": 3,
        "seed": 1,
    }

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["bundles"]
    for bundle in data["bundles"]:
        assert len(bundle["items"]) == 3
        assert 300 <= bundle["totals"]["calories"] <= 330
    assert any("截斷" in w for w in data["warnings"])


async def test_recommend_given_node_cap_not_hit_will_not_warn_truncation(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(4):
        await food_catalog_factory.create_food(name=f"食物{index}", vendor_ids=[vendor], calories=f"{100 + index}.0")
    body = {"templates": [{"slots": [{}, {}]}], "nutrient_ranges": {"calories": {"min": 150, "max": 250}}, "seed": 1}

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    assert not any("截斷" in w for w in response.json()["data"]["warnings"])


async def test_recommend_given_pool_will_group_by_slot_drop_over_max_and_honor_filters_and_pool_size(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    staple_cat, drink_cat = await food_catalog_factory.create_category(), await food_catalog_factory.create_category()
    staples = [
        await food_catalog_factory.create_food(
            name=f"主食{c}", vendor_ids=[vendor], category_id=staple_cat, calories=c, allergens=[]
        )
        for c in ("100.0", "200.0", "300.0", "301.0", "900.0")
    ]
    drinks = [
        await food_catalog_factory.create_food(
            name=f"飲{c}", vendor_ids=[vendor], category_id=drink_cat, calories=c, allergens=[]
        )
        for c in ("10.0", "20.0", "400.0")
    ]
    peanut = await food_catalog_factory.create_food(
        name="花生", vendor_ids=[vendor], category_id=drink_cat, calories="30.0", allergens=["peanut"]
    )
    unknown = await food_catalog_factory.create_food(
        name="未知過敏原", vendor_ids=[vendor], category_id=drink_cat, calories="40.0"
    )
    body = {
        "templates": [{"slots": [{"category_ids": [staple_cat]}, {"category_ids": [drink_cat]}]}],
        "nutrient_ranges": {"calories": {"max": 300}},
        "filters": {"exclude_allergens": ["peanut"]},
        "seed": 4,
    }

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    pools = {(p["template_index"], p["slot_index"]): p for p in response.json()["data"]["pools"]}
    assert set(pools) == {(0, 0), (0, 1)}
    assert {c["food_id"] for c in pools[(0, 0)]["items"]} == set(staples[:3])  # 301、900 單品超 300
    assert {c["food_id"] for c in pools[(0, 1)]["items"]} == set(drinks[:2])  # 400 超標；花生與未知過敏原排除
    assert {peanut, unknown}.isdisjoint({c["food_id"] for c in pools[(0, 1)]["items"]})
    assert all(c["category_id"] == staple_cat for c in pools[(0, 0)]["items"])
    limited = (await async_client.post(_URL, headers=headers, json={**body, "pool_size": 2})).json()["data"]["pools"]
    assert [len(p["items"]) for p in limited] == [2, 2]


async def test_recommend_given_pool_size_default_and_max_will_return_20_and_50_per_slot(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(60):
        await food_catalog_factory.create_food(name=f"量{index}", vendor_ids=[vendor], calories="100.0")
    body: dict[str, object] = {"templates": [{"slots": [{}]}], "seed": 1}

    default = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]
    maximum = (await async_client.post(_URL, headers=headers, json={**body, "pool_size": 50})).json()["data"]
    too_large = await async_client.post(_URL, headers=headers, json={**body, "pool_size": 51})

    assert len(default["pools"][0]["items"]) == 20
    assert len(maximum["pools"][0]["items"]) == 50
    assert too_large.status_code == 422


async def test_recommend_given_same_seed_will_return_identical_pools_and_pool_size_will_not_change_bundles(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    for index in range(60):
        await food_catalog_factory.create_food(name=f"同{index}", vendor_ids=[vendor], calories=f"{100 + index}.0")
    body: dict[str, object] = {"templates": [{"slots": [{}, {}]}], "bundle_count": 3, "seed": 8}

    first = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]
    again = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]
    small = (await async_client.post(_URL, headers=headers, json={**body, "pool_size": 1})).json()["data"]

    assert first == again
    assert first["bundles"]
    assert small["bundles"] == first["bundles"]
    assert small["warnings"] == first["warnings"]
    assert [len(p["items"]) for p in small["pools"]] == [1, 1]


async def test_recommend_given_no_combo_will_return_200_with_empty_bundles_template_warning_and_full_pool(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    ids = [
        await food_catalog_factory.create_food(name=f"低{c}", vendor_ids=[vendor], calories=c)
        for c in ("100.0", "110.0", "120.0")
    ]
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {"calories": {"min": 5000}}, "seed": 1}

    response = await async_client.post(_URL, headers=headers, json=body)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["bundles"] == []
    assert any(w.startswith("Template 0：") for w in data["warnings"])
    assert {c["food_id"] for c in data["pools"][0]["items"]} == set(ids)


async def test_recommend_given_package_over_max_but_serving_under_will_drop_from_pool(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, food_catalog_factory: FoodCatalogFactory
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    ids: dict[str, int] = {}
    for name, calories, servings in (
        ("兩份超標", "300.0", "2.00"),  # 每份 300 未超，整包 600 > 500
        ("單份合格", "300.0", "1.00"),
        ("邊界", "250.0", "2.00"),  # 整包 500
        ("差一點超標", "251.0", "2.00"),  # 整包 502
        ("半份合格", "900.0", "0.50"),  # 每份超標，整包 450
    ):
        ids[name] = await food_catalog_factory.create_food(
            name=name, vendor_ids=[vendor], calories=calories, total_servings=servings
        )
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {"calories": {"max": 500}}, "seed": 1}

    data = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]

    assert {c["food_id"] for c in data["pools"][0]["items"]} == {ids["單份合格"], ids["邊界"], ids["半份合格"]}


@pytest.mark.parametrize("nutrient", ["protein", "fat", "carbohydrates"])
async def test_recommend_given_only_one_macro_over_max_will_drop_exactly_that_food_from_pool(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    food_catalog_factory: FoodCatalogFactory,
    nutrient: str,
) -> None:
    headers = await _headers(async_client, api_user_factory)
    vendor = await food_catalog_factory.create_vendor()
    ids: dict[str, int] = {}
    for name, servings, value in (
        ("邊界", "2.00", "5.00"),  # 整包 10
        ("兩份超標", "2.00", "6.00"),  # 每份 6 未超，整包 12
        ("單份超標", "1.00", "11.00"),
        ("恰好", "1.00", "10.00"),
    ):
        macro: dict[str, Any] = {nutrient: value}
        ids[name] = await food_catalog_factory.create_food(
            name=name, vendor_ids=[vendor], total_servings=servings, **macro
        )
    ids["高熱量"] = await food_catalog_factory.create_food(name="高熱量", vendor_ids=[vendor], calories="9999.0")
    body = {"templates": [{"slots": [{}]}], "nutrient_ranges": {nutrient: {"max": 10}}, "seed": 1}

    data = (await async_client.post(_URL, headers=headers, json=body)).json()["data"]

    assert {c["food_id"] for c in data["pools"][0]["items"]} == {ids["邊界"], ids["恰好"], ids["高熱量"]}
