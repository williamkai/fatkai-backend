from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.shared.constants import ModuleCode
from tests.integration.api.nutrition_catalog_test_support import admin_headers, data_of, unique_suffix
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_V1 = settings.API_V1_STR
_ADMIN_CATEGORIES = f"{_V1}/admin/shop/categories/"
_ADMIN_PRODUCTS = f"{_V1}/admin/shop/products/"
_CATEGORIES = f"{_V1}/shop/categories/"
_PRODUCTS = f"{_V1}/shop/products/"
_UPLOAD = f"{_V1}/files/upload"
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("app.features.file.services.file_service.UPLOAD_DIR", tmp_path)
    return tmp_path


async def _create_category(client: AsyncClient, admin: dict[str, str], **overrides: Any) -> dict[str, Any]:
    payload = {"name": f"測試分類{unique_suffix()}", **overrides}
    return data_of(await client.post(_ADMIN_CATEGORIES, headers=admin, json=payload))


async def _create_product(client: AsyncClient, admin: dict[str, str], **overrides: Any) -> dict[str, Any]:
    if "category_id" not in overrides:
        overrides["category_id"] = (await _create_category(client, admin))["id"]
    payload = {
        "name": f"測試商品{unique_suffix()}",
        "is_listed": True,
        "variants": [{"name": "藍色", "price": 390}, {"name": "紅色", "price": 450}],
        **overrides,
    }
    return data_of(await client.post(_ADMIN_PRODUCTS, headers=admin, json=payload))


async def _upload_image(client: AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await client.post(_UPLOAD, headers=headers, files={"file": ("p.png", _MINIMAL_PNG, "image/png")})
    return data_of(response)


async def test_admin_shop_given_regular_user_will_return_access_denied(
    async_client: AsyncClient, api_user_factory: ApiUserFactory
) -> None:
    headers = auth_headers(await async_login(async_client, await api_user_factory.create()))

    for url in (_ADMIN_CATEGORIES, _ADMIN_PRODUCTS):
        response = await async_client.get(url, headers=headers)
        assert response.status_code == 403


async def test_shop_routes_given_shop_disabled_will_return_not_found(
    async_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await admin_headers(async_client)
    monkeypatch.setattr(settings, "SHOP_ENABLED", False)

    assert (await async_client.get(_CATEGORIES)).status_code == 404
    assert (await async_client.get(_PRODUCTS)).status_code == 404
    assert (await async_client.get(_ADMIN_PRODUCTS, headers=admin)).status_code == 404
    # 未登入者先被登入檢查擋下，不透露功能是否存在
    assert (await async_client.get(_ADMIN_PRODUCTS)).status_code == 401


async def test_category_lifecycle_given_admin_will_create_rename_deactivate_and_delete(
    async_client: AsyncClient,
) -> None:
    admin = await admin_headers(async_client)
    category = await _create_category(async_client, admin)
    assert category["is_active"] is True
    assert category["id"] in {item["id"] for item in data_of(await async_client.get(_CATEGORIES))}

    duplicate = await async_client.post(_ADMIN_CATEGORIES, headers=admin, json={"name": category["name"].upper()})
    assert duplicate.status_code == 409

    url = f"{_ADMIN_CATEGORIES}{category['id']}"
    patched = data_of(await async_client.patch(url, headers=admin, json={"is_active": False, "sort_order": 5}))
    assert (patched["is_active"], patched["sort_order"]) == (False, 5)
    assert category["id"] not in {item["id"] for item in data_of(await async_client.get(_CATEGORIES))}
    assert category["id"] in {item["id"] for item in data_of(await async_client.get(_ADMIN_CATEGORIES, headers=admin))}

    assert data_of(await async_client.delete(url, headers=admin)) is True
    assert (await async_client.patch(url, headers=admin, json={"name": "不存在"})).status_code == 404


async def test_delete_category_given_product_uses_it_will_return_conflict(async_client: AsyncClient) -> None:
    admin = await admin_headers(async_client)
    product = await _create_product(async_client, admin)

    response = await async_client.delete(f"{_ADMIN_CATEGORIES}{product['category_id']}", headers=admin)

    assert response.status_code == 409


async def test_create_product_given_variants_and_images_will_show_on_public_pages(
    async_client: AsyncClient, upload_dir: Path
) -> None:
    admin = await admin_headers(async_client)
    cover = await _upload_image(async_client, admin)
    second = await _upload_image(async_client, admin)

    product = await _create_product(async_client, admin, image_file_ids=[cover["id"], second["id"]])

    assert [(v["name"], v["price"], v["sort_order"]) for v in product["variants"]] == [
        ("藍色", 390, 0),
        ("紅色", 450, 1),
    ]
    assert [image["file_id"] for image in product["images"]] == [cover["id"], second["id"]]
    listed = data_of(await async_client.get(_PRODUCTS, params={"category_id": product["category_id"]}))
    assert listed["total"] == 1
    item = listed["items"][0]
    assert (item["id"], item["min_price"], item["has_multiple_prices"]) == (product["id"], 390, True)
    assert item["cover_image_url"] == cover["url"]
    detail = data_of(await async_client.get(f"{_PRODUCTS}{product['id']}"))
    assert [variant["name"] for variant in detail["variants"]] == ["藍色", "紅色"]
    assert [image["url"] for image in detail["images"]] == [cover["url"], second["url"]]


async def test_update_product_given_variant_list_will_update_add_and_remove_by_id(async_client: AsyncClient) -> None:
    admin = await admin_headers(async_client)
    product = await _create_product(async_client, admin)
    blue, red = product["variants"]
    url = f"{_ADMIN_PRODUCTS}{product['id']}"

    # 紅色被移除後，同一次請求的新規格可沿用它的名稱；藍色改價並排到後面
    payload = {"variants": [{"name": "紅色", "price": 500}, {"id": blue["id"], "name": "藍色", "price": 420}]}
    updated = data_of(await async_client.patch(url, headers=admin, json=payload))

    variants = updated["variants"]
    assert [(v["name"], v["price"], v["sort_order"]) for v in variants] == [("紅色", 500, 0), ("藍色", 420, 1)]
    assert variants[1]["id"] == blue["id"]
    assert variants[0]["id"] not in {blue["id"], red["id"]}
    fetched = data_of(await async_client.get(url, headers=admin))
    assert fetched["variants"] == variants


async def test_update_product_given_image_list_will_replace_and_reorder(
    async_client: AsyncClient, upload_dir: Path
) -> None:
    admin = await admin_headers(async_client)
    first, second, third = [await _upload_image(async_client, admin) for _ in range(3)]
    product = await _create_product(async_client, admin, image_file_ids=[first["id"], second["id"]])
    url = f"{_ADMIN_PRODUCTS}{product['id']}"

    updated = data_of(await async_client.patch(url, headers=admin, json={"image_file_ids": [third["id"], first["id"]]}))

    assert [image["file_id"] for image in updated["images"]] == [third["id"], first["id"]]
    assert [variant["name"] for variant in updated["variants"]] == ["藍色", "紅色"]
    cleared = data_of(await async_client.patch(url, headers=admin, json={"image_file_ids": []}))
    assert cleared["images"] == []


@pytest.mark.parametrize(
    "hide",
    [
        {"is_listed": False},
        {"variants": [{"name": "唯一", "price": 100, "is_listed": False}]},
    ],
)
async def test_public_product_given_unlisted_product_or_no_listed_variant_will_be_hidden(
    async_client: AsyncClient, hide: dict[str, Any]
) -> None:
    admin = await admin_headers(async_client)
    product = await _create_product(async_client, admin)

    data_of(await async_client.patch(f"{_ADMIN_PRODUCTS}{product['id']}", headers=admin, json=hide))

    assert (await async_client.get(f"{_PRODUCTS}{product['id']}")).status_code == 404
    listed = data_of(await async_client.get(_PRODUCTS, params={"category_id": product["category_id"]}))
    assert listed["total"] == 0


async def test_public_product_given_partly_unlisted_variants_or_inactive_category_will_filter(
    async_client: AsyncClient,
) -> None:
    admin = await admin_headers(async_client)
    variants = [{"name": "小", "price": 120, "is_listed": False}, {"name": "大", "price": 320}]
    product = await _create_product(async_client, admin, variants=variants)

    detail = data_of(await async_client.get(f"{_PRODUCTS}{product['id']}"))
    assert [variant["name"] for variant in detail["variants"]] == ["大"]
    listed = data_of(await async_client.get(_PRODUCTS, params={"category_id": product["category_id"]}))
    assert (listed["items"][0]["min_price"], listed["items"][0]["has_multiple_prices"]) == (320, False)

    category_url = f"{_ADMIN_CATEGORIES}{product['category_id']}"
    data_of(await async_client.patch(category_url, headers=admin, json={"is_active": False}))
    assert (await async_client.get(f"{_PRODUCTS}{product['id']}")).status_code == 404


async def test_delete_product_given_admin_will_hide_everywhere_and_release_images(
    async_client: AsyncClient, upload_dir: Path
) -> None:
    admin = await admin_headers(async_client)
    image = await _upload_image(async_client, admin)
    product = await _create_product(async_client, admin, image_file_ids=[image["id"]])
    url = f"{_ADMIN_PRODUCTS}{product['id']}"

    assert data_of(await async_client.delete(url, headers=admin)) is True

    assert (await async_client.get(url, headers=admin)).status_code == 404
    assert (await async_client.get(f"{_PRODUCTS}{product['id']}")).status_code == 404
    listed = data_of(
        await async_client.get(_ADMIN_PRODUCTS, headers=admin, params={"category_id": product["category_id"]})
    )
    assert listed["total"] == 0
    # 圖片關聯已解除，同一張圖可再掛到其他商品
    reused = await _create_product(async_client, admin, image_file_ids=[image["id"]])
    assert [item["file_id"] for item in reused["images"]] == [image["id"]]


@pytest.mark.parametrize(
    "overrides",
    [
        {"variants": []},
        {"variants": [{"name": "同名", "price": 100}, {"name": "同名", "price": 200}]},
        {"variants": [{"name": "免費", "price": 0}]},
        {"variants": [{"id": 1, "name": "帶 id", "price": 100}]},
    ],
)
async def test_create_product_given_invalid_variants_will_return_validation_error(
    async_client: AsyncClient, overrides: dict[str, Any]
) -> None:
    admin = await admin_headers(async_client)
    category = await _create_category(async_client, admin)
    payload = {"category_id": category["id"], "name": "無效商品", **overrides}

    response = await async_client.post(_ADMIN_PRODUCTS, headers=admin, json=payload)

    assert response.status_code == 422


async def test_write_product_given_unusable_references_will_reject_without_partial_write(
    async_client: AsyncClient, api_user_factory: ApiUserFactory, upload_dir: Path
) -> None:
    admin = await admin_headers(async_client)
    user = await api_user_factory.create(module_codes=frozenset({ModuleCode.FILES}))
    foreign = await _upload_image(async_client, auth_headers(await async_login(async_client, user)))
    inactive = await _create_category(async_client, admin, is_active=False)
    product = await _create_product(async_client, admin)
    url = f"{_ADMIN_PRODUCTS}{product['id']}"

    variants = [{"name": "A", "price": 100}]
    bad_category = {"category_id": inactive["id"], "name": "停用分類商品", "variants": variants}
    assert (await async_client.post(_ADMIN_PRODUCTS, headers=admin, json=bad_category)).status_code == 400
    # 他人的一般附件不可引用，且同一請求的名稱變更不得生效
    bad_image = {"name": "不該被寫入", "image_file_ids": [foreign["id"]]}
    assert (await async_client.patch(url, headers=admin, json=bad_image)).status_code == 404
    bad_variant = {"name": "不該被寫入", "variants": [{"id": 999_999_999, "name": "X", "price": 1}]}
    assert (await async_client.patch(url, headers=admin, json=bad_variant)).status_code == 404
    assert data_of(await async_client.get(url, headers=admin))["name"] == product["name"]
