from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.database.redis import redis_manager
from app.features.shop.constants import STORE_MAP_KEY_PREFIX
from app.features.shop.models import ShippingAddress, ShippingMethod
from app.shared.constants import ShippingKind
from app.utils.date_utils import now_utc
from tests.integration.api.nutrition_catalog_test_support import admin_headers, data_of
from tests.support.api_client import async_login, auth_headers
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, ShopFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_METHODS = f"{settings.API_V1_STR}/shop/shipping-methods/"
_ADMIN_METHODS = f"{settings.API_V1_STR}/admin/shop/shipping-methods/"
_ADDRESSES = f"{settings.API_V1_STR}/shop/shipping-addresses/"
_MAP = f"{settings.API_V1_STR}/shop/store-map"
_HOME: dict[str, Any] = {
    "kind": "home_delivery",
    "recipient_name": "測試 User",
    "recipient_phone": "0912345678",
    "postal_code": "100",
    "city": "臺北市",
    "district": "中正區",
    "address_line": "測試路 1 號",
}
_STORE: dict[str, Any] = {
    "kind": "store_pickup",
    "recipient_name": "測試 User",
    "recipient_phone": "0912345678",
    "store_brand": "seven_eleven",
    "store_id": "001234",
    "store_name": "測試門市",
    "store_address": "測試路 2 號",
}


async def _user_headers(client: AsyncClient, factory: ApiUserFactory) -> dict[str, str]:
    return auth_headers(await async_login(client, await factory.create()))


async def _map_session(client: AsyncClient, headers: dict[str, str], brand: str = "seven_eleven") -> dict[str, Any]:
    return data_of(await client.post(f"{_MAP}/sessions", headers=headers, json={"store_brand": brand}))


def _callback(session: dict[str, Any], **overrides: str) -> dict[str, str]:
    fields = session["fields"]
    return {
        "MerchantID": fields["MerchantID"],
        "MerchantTradeNo": fields["MerchantTradeNo"],
        "LogisticsSubType": fields["LogisticsSubType"],
        "ExtraData": session["token"],
        "CVSStoreID": "001234",
        "CVSStoreName": "測試門市",
        "CVSAddress": "測試路 2 號",
        **overrides,
    }


async def test_shipping_methods_given_inactive_deleted_and_sort_orders_will_return_only_visible_sorted_rows(
    async_client: AsyncClient,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    ids = await ShopFactory(transactional_session_factory).create_shipping_methods(
        [
            {"sort_order": 8},
            {"sort_order": 1},
            {"is_active": False},
            {"deleted_at": now_utc()},
        ]
    )
    expected = [ids[1], ids[0]]
    result = data_of(await async_client.get(_METHODS))
    assert [row["id"] for row in result] == expected
    assert set(result[0]) == {"id", "name", "kind", "store_brand", "fee", "free_shipping_threshold"}
    admin = await admin_headers(async_client)
    assert len(data_of(await async_client.get(_ADMIN_METHODS, headers=admin))) == 3


async def test_shipping_method_crud_given_admin_will_validate_patch_and_soft_delete(
    async_client: AsyncClient,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    admin = await admin_headers(async_client)
    created = data_of(
        await async_client.post(
            _ADMIN_METHODS,
            headers=admin,
            json={
                "name": "宅配",
                "kind": "home_delivery",
                "fee": 80,
                "free_shipping_threshold": 1000,
            },
        )
    )
    url = f"{_ADMIN_METHODS}{created['id']}"
    invalid = await async_client.patch(url, headers=admin, json={"kind": "store_pickup"})
    assert (invalid.status_code, invalid.json()["code"]) == (400, "SHOP_SHIPPING_FIELDS_INVALID")
    updated = data_of(
        await async_client.patch(
            url,
            headers=admin,
            json={
                "name": "超商取貨",
                "kind": "store_pickup",
                "store_brand": "family_mart",
                "fee": 60,
                "free_shipping_threshold": None,
                "is_active": False,
                "sort_order": 7,
            },
        )
    )
    assert (updated["free_shipping_threshold"], updated["fee"], updated["sort_order"]) == (None, 60, 7)
    assert data_of(await async_client.get(_METHODS)) == []
    assert (await async_client.patch(url, headers=admin, json={"kind": "home_delivery"})).status_code == 400
    assert (
        await async_client.patch(url, headers=admin, json={"kind": "home_delivery", "store_brand": None})
    ).status_code == 200
    assert data_of(await async_client.delete(url, headers=admin)) is True
    assert (await async_client.patch(url, headers=admin, json={"fee": 1})).status_code == 404
    assert (await async_client.delete(url, headers=admin)).status_code == 404
    async with transactional_session_factory() as session:
        row = (await session.execute(select(ShippingMethod).where(ShippingMethod.id == created["id"]))).scalar_one()
        assert row.deleted_at is not None


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "宅配", "kind": "home_delivery", "store_brand": "seven_eleven", "fee": 80},
        {"name": "取貨", "kind": "store_pickup", "fee": 60},
        {"name": "宅配", "kind": "home_delivery", "fee": -1},
        {"name": "宅配", "kind": "home_delivery", "fee": 1.5},
        {"name": "宅配", "kind": "home_delivery", "fee": 80, "free_shipping_threshold": -1},
    ],
)
async def test_shipping_method_create_given_invalid_fields_will_reject_before_database(
    async_client: AsyncClient,
    payload: dict[str, Any],
) -> None:
    response = await async_client.post(_ADMIN_METHODS, headers=await admin_headers(async_client), json=payload)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize("field", ["name", "kind", "fee", "is_active", "sort_order"])
async def test_shipping_method_patch_given_required_field_null_will_return_422(
    async_client: AsyncClient,
    field: str,
) -> None:
    response = await async_client.patch(
        f"{_ADMIN_METHODS}1", headers=await admin_headers(async_client), json={field: None}
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", _ADMIN_METHODS),
        ("POST", _ADMIN_METHODS),
        ("PATCH", f"{_ADMIN_METHODS}1"),
        ("DELETE", f"{_ADMIN_METHODS}1"),
    ],
)
async def test_shipping_method_admin_given_regular_user_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    method: str,
    path: str,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    assert (await async_client.request(method, path, headers=headers, json={})).status_code == 403


@pytest.mark.parametrize("payload", [_HOME, _STORE, _STORE | {"store_brand": "ok_mart"}])
async def test_shipping_address_crud_given_valid_kind_will_create_edit_and_soft_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
    payload: dict[str, Any],
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    address = data_of(await async_client.post(_ADDRESSES, headers=headers, json=payload))
    assert address["is_default"] is True
    assert address["kind"] == payload["kind"]
    url = f"{_ADDRESSES}{address['id']}"
    changed = data_of(await async_client.patch(url, headers=headers, json={"recipient_name": "新收件人"}))
    assert changed["recipient_name"] == "新收件人"
    assert len(data_of(await async_client.get(_ADDRESSES, headers=headers))) == 1
    assert data_of(await async_client.delete(url, headers=headers)) is True
    assert data_of(await async_client.get(_ADDRESSES, headers=headers)) == []
    assert (await async_client.patch(url, headers=headers, json={})).status_code == 404
    async with transactional_session_factory() as session:
        row = (await session.execute(select(ShippingAddress).where(ShippingAddress.id == address["id"]))).scalar_one()
        assert row.deleted_at is not None


@pytest.mark.parametrize(
    "payload",
    [
        *[
            _HOME | {field: None}
            for field in ("postal_code", "city", "district", "address_line", "recipient_name", "recipient_phone")
        ],
        *[_STORE | {field: None} for field in ("store_brand", "store_id", "store_name", "store_address")],
        _HOME | {"store_brand": "seven_eleven"},
        _HOME | {"store_id": "123"},
        _STORE | {"postal_code": "100"},
        _STORE | {"city": "臺北市"},
        _HOME | {"postal_code": "12"},
        _HOME | {"postal_code": "12abc"},
        _HOME | {"postal_code": "1234567"},
        _HOME | {"recipient_phone": "0212345678"},
        _STORE | {"recipient_phone": "+886912345678"},
        _HOME | {"city": " "},
        _STORE | {"store_id": " "},
    ],
)
async def test_shipping_address_create_given_invalid_kind_fields_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    payload: dict[str, Any],
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    response = await async_client.post(_ADDRESSES, headers=headers, json=payload)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize(
    "payload,status",
    [
        ({"kind": "store_pickup"}, 422),
        ({"recipient_phone": None}, 422),
        ({"is_default": None}, 422),
        ({"postal_code": None}, 400),
        ({"store_brand": "seven_eleven"}, 400),
    ],
)
async def test_shipping_address_patch_given_kind_or_invalid_merged_fields_will_reject(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    payload: dict[str, Any],
    status: int,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    address = data_of(await async_client.post(_ADDRESSES, headers=headers, json=_HOME))
    response = await async_client.patch(f"{_ADDRESSES}{address['id']}", headers=headers, json=payload)
    assert response.status_code == status
    assert data_of(await async_client.get(_ADDRESSES, headers=headers))[0]["postal_code"] == "100"


async def test_shipping_address_defaults_given_two_kinds_will_switch_only_own_same_kind_and_sort(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    first = data_of(await async_client.post(_ADDRESSES, headers=headers, json=_HOME))
    second = data_of(await async_client.post(_ADDRESSES, headers=headers, json=_HOME))
    third = data_of(await async_client.post(_ADDRESSES, headers=headers, json=_HOME))
    store = data_of(await async_client.post(_ADDRESSES, headers=headers, json=_STORE))
    assert first["is_default"] and store["is_default"] and not second["is_default"]
    assert [row["id"] for row in data_of(await async_client.get(_ADDRESSES, headers=headers))] == [
        store["id"],
        first["id"],
        third["id"],
        second["id"],
    ]
    await async_client.patch(f"{_ADDRESSES}{second['id']}", headers=headers, json={"is_default": True})
    homes = data_of(await async_client.get(_ADDRESSES, headers=headers, params={"kind": "home_delivery"}))
    assert [(row["id"], row["is_default"]) for row in homes] == [
        (second["id"], True),
        (third["id"], False),
        (first["id"], False),
    ]
    stores = data_of(await async_client.get(_ADDRESSES, headers=headers, params={"store_brand": "seven_eleven"}))
    assert stores == [store]
    # 建立新預設也必須先清除同種類的原預設。
    newest = data_of(await async_client.post(_ADDRESSES, headers=headers, json=_HOME | {"is_default": True}))
    homes = data_of(await async_client.get(_ADDRESSES, headers=headers, params={"kind": "home_delivery"}))
    assert [row["id"] for row in homes if row["is_default"]] == [newest["id"]]


async def test_shipping_address_cap_given_twenty_active_rows_will_reject_twenty_first_and_allow_after_delete(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, user))
    factory = ShopFactory(transactional_session_factory)
    ids = await factory.create_shipping_addresses(user_id=user.user_id, count=20)
    await factory.create_shipping_addresses(
        user_id=user.user_id, count=1, kind=ShippingKind.STORE_PICKUP, deleted_at=now_utc()
    )
    address_id = ids[0]
    response = await async_client.post(_ADDRESSES, headers=headers, json=_HOME)
    assert (response.status_code, response.json()["code"]) == (409, "SHOP_ADDRESS_LIMIT")
    assert len(data_of(await async_client.get(_ADDRESSES, headers=headers))) == 20
    assert (await async_client.delete(f"{_ADDRESSES}{address_id}", headers=headers)).status_code == 200
    assert (await async_client.post(_ADDRESSES, headers=headers, json=_HOME)).status_code == 200


async def test_shipping_address_owner_given_another_users_id_will_hide_rows_and_match_missing_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await _user_headers(async_client, api_user_factory)
    address = data_of(await async_client.post(_ADDRESSES, headers=owner, json=_HOME))
    other = await _user_headers(async_client, api_user_factory)
    own_other = data_of(await async_client.post(_ADDRESSES, headers=other, json=_HOME))
    assert data_of(await async_client.get(_ADDRESSES, headers=other)) == [own_other]
    for method in ("PATCH", "DELETE"):
        foreign = await async_client.request(
            method, f"{_ADDRESSES}{address['id']}", headers=other, json={"is_default": True}
        )
        missing = await async_client.request(
            method, f"{_ADDRESSES}2147483647", headers=other, json={"is_default": True}
        )
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()
    assert data_of(await async_client.get(_ADDRESSES, headers=owner)) == [address]


@pytest.mark.parametrize(
    "c2c,brand,subtype",
    [
        (True, "seven_eleven", "UNIMARTC2C"),
        (True, "family_mart", "FAMIC2C"),
        (True, "hi_life", "HILIFEC2C"),
        (False, "seven_eleven", "UNIMART"),
        (False, "family_mart", "FAMI"),
        (False, "hi_life", "HILIFE"),
    ],
)
async def test_store_map_given_supported_brand_will_return_exact_form_and_consume_selected_store_once(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    monkeypatch: pytest.MonkeyPatch,
    c2c: bool,
    brand: str,
    subtype: str,
) -> None:
    monkeypatch.setattr(settings, "ECPAY_LOGISTICS_C2C", c2c)
    headers = await _user_headers(async_client, api_user_factory)
    session = await _map_session(async_client, headers, brand)
    fields = session["fields"]
    assert set(fields) == {
        "MerchantID",
        "MerchantTradeNo",
        "LogisticsType",
        "LogisticsSubType",
        "IsCollection",
        "ServerReplyURL",
        "ExtraData",
    }
    assert fields["LogisticsSubType"] == subtype and fields["LogisticsType"] == "CVS" and fields["IsCollection"] == "N"
    assert fields["ExtraData"] == session["token"] and len(session["token"]) == 20
    assert fields["MerchantTradeNo"].isalnum() and len(fields["MerchantTradeNo"]) <= 20
    assert session["action_url"] == str(settings.ECPAY_LOGISTICS_MAP_URL)
    assert fields["ServerReplyURL"] == f"{str(settings.SERVER.base_url).rstrip('/')}{_MAP}/callback"
    async with redis_manager.get_client() as redis:
        assert 0 < await redis.ttl(f"{STORE_MAP_KEY_PREFIX}{session['token']}") <= 900
    # callback 刻意不送 Cookie；Origin 模擬 ECPay 的跨站表單。
    response = await async_client.post(
        f"{_MAP}/callback", data=_callback(session), headers={"Origin": "https://logistics-stage.ecpay.com.tw"}
    )
    assert response.status_code == 303
    assert parse_qs(urlsplit(response.headers["location"]).query) == {"store_map_token": [session["token"]]}
    selected = data_of(await async_client.get(f"{_MAP}/sessions/{session['token']}", headers=headers))
    assert selected == {
        "store_brand": brand,
        "store_id": "001234",
        "store_name": "測試門市",
        "store_address": "測試路 2 號",
    }
    again = await async_client.get(f"{_MAP}/sessions/{session['token']}", headers=headers)
    assert (again.status_code, again.json()["code"]) == (404, "SHOP_STORE_MAP_NOT_FOUND")


async def test_store_map_fetch_given_unselected_or_wrong_user_will_not_consume_owners_session(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    owner = await _user_headers(async_client, api_user_factory)
    other = await _user_headers(async_client, api_user_factory)
    session = await _map_session(async_client, owner)
    url = f"{_MAP}/sessions/{session['token']}"
    assert (await async_client.get(url, headers=owner)).status_code == 404
    assert (await async_client.get(url, headers=other)).status_code == 404
    assert (await async_client.post(f"{_MAP}/callback", data=_callback(session))).status_code == 303
    assert (await async_client.get(url, headers=other)).status_code == 404
    assert (await async_client.get(url, headers=owner)).status_code == 200


@pytest.mark.parametrize(
    "field,value",
    [
        ("LogisticsSubType", "FAMIC2C"),
        ("MerchantID", "1234567"),
        ("MerchantTradeNo", "wrongtrade"),
    ],
)
async def test_store_map_callback_given_mismatched_session_fields_will_redirect_error_without_writing(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    field: str,
    value: str,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    session = await _map_session(async_client, headers)
    response = await async_client.post(f"{_MAP}/callback", data=_callback(session, **{field: value}))
    assert response.status_code == 303 and "store_map_error=invalid_session" in response.headers["location"]
    assert (await async_client.get(f"{_MAP}/sessions/{session['token']}", headers=headers)).status_code == 404
    valid = await async_client.post(f"{_MAP}/callback", data=_callback(session))
    assert "store_map_token=" in valid.headers["location"]


async def test_store_map_callback_given_replay_will_preserve_first_selection_and_remain_expiring(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    session = await _map_session(async_client, headers)
    assert (
        "store_map_token=" in (await async_client.post(f"{_MAP}/callback", data=_callback(session))).headers["location"]
    )
    replay = await async_client.post(f"{_MAP}/callback", data=_callback(session, CVSStoreID="999999"))
    assert "store_map_error=invalid_session" in replay.headers["location"]
    async with redis_manager.get_client() as redis:
        assert 0 < await redis.ttl(f"{STORE_MAP_KEY_PREFIX}{session['token']}") <= 900
    selected = data_of(await async_client.get(f"{_MAP}/sessions/{session['token']}", headers=headers))
    assert selected["store_id"] == "001234"


@pytest.mark.parametrize("expired", [True, False])
async def test_store_map_given_expired_or_unknown_session_will_redirect_callback_and_return_fetch_not_found(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    expired: bool,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    session = await _map_session(async_client, headers)
    if expired:
        async with redis_manager.get_client() as redis:
            await redis.pexpire(f"{STORE_MAP_KEY_PREFIX}{session['token']}", 0)
    else:
        session["token"] = "unknown"
    response = await async_client.post(f"{_MAP}/callback", data=_callback(session))
    assert response.status_code == 303 and "store_map_error=invalid_session" in response.headers["location"]
    assert (await async_client.get(f"{_MAP}/sessions/{session['token']}", headers=headers)).status_code == 404


@pytest.mark.parametrize(
    "field,value",
    [
        ("CVSStoreID", "1" * 10),
        ("CVSStoreName", "名" * 11),
        ("CVSAddress", "址" * 61),
        ("MerchantID", "1" * 11),
        ("MerchantTradeNo", "!invalid"),
        ("ExtraData", "a" * 21),
        ("LogisticsSubType", "OKMART"),
        ("CVSStoreName", " "),
    ],
)
async def test_store_map_callback_given_invalid_form_fields_will_redirect_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    field: str,
    value: str,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    session = await _map_session(async_client, headers)
    response = await async_client.post(f"{_MAP}/callback", data=_callback(session, **{field: value}))
    assert response.status_code == 303 and "store_map_error=invalid_session" in response.headers["location"]


async def test_store_map_create_given_ok_mart_will_return_typed_unsupported_error(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    headers = await _user_headers(async_client, api_user_factory)
    response = await async_client.post(f"{_MAP}/sessions", headers=headers, json={"store_brand": "ok_mart"})
    assert (response.status_code, response.json()["code"]) == (400, "SHOP_STORE_MAP_UNSUPPORTED")


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", _METHODS),
        ("GET", _ADMIN_METHODS),
        ("POST", _ADMIN_METHODS),
        ("PATCH", f"{_ADMIN_METHODS}1"),
        ("DELETE", f"{_ADMIN_METHODS}1"),
        ("GET", _ADDRESSES),
        ("POST", _ADDRESSES),
        ("PATCH", f"{_ADDRESSES}1"),
        ("DELETE", f"{_ADDRESSES}1"),
        ("POST", f"{_MAP}/sessions"),
        ("POST", f"{_MAP}/callback"),
        ("GET", f"{_MAP}/sessions/unknown"),
    ],
)
async def test_new_shop_routes_given_shop_disabled_will_return_404(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
) -> None:
    headers = await admin_headers(async_client)
    monkeypatch.setattr(settings, "SHOP_ENABLED", False)
    response = await async_client.request(method, path, headers=headers, json={})
    assert response.status_code == 404
