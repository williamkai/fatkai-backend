"""購物車 API：設定數量、讀取、上限、可用量與到期（issue #22 情境 1～19）。"""

from datetime import timedelta
from typing import Any

import pytest

from app.core.config import settings
from app.shared.constants import CartStatus, MealSessionStatus
from app.utils.date_utils import now_utc
from tests.integration.api.restaurant_cart_test_support import CartSetup, assert_error, expiry
from tests.integration.api.restaurant_cart_test_support import (
    cart_setup as cart_setup,  # noqa: PLC0414
)
from tests.integration.api.restaurant_test_support import data_of

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_ROOT = f"{settings.API_V1_STR}/restaurant"


async def test_set_cart_item_given_first_item_will_create_cart_with_hold_expiry(cart_setup: CartSetup) -> None:
    setup = cart_setup
    await setup.settings(cart_hold_minutes=20)
    meal = await setup.meal()
    item, menu = await setup.item(meal)
    before = now_utc()
    cart = data_of(await setup.put(meal, item, 2))
    after = now_utc()
    assert before + timedelta(minutes=20) <= expiry(cart["expires_at"]) <= after + timedelta(minutes=20)
    assert cart["meal_session"]["id"] == meal
    assert (cart["total_quantity"], cart["total_amount"]) == (2, 240)
    assert (cart["items"][0]["menu_item_id"], cart["items"][0]["subtotal"]) == (menu, 240)
    assert cart["nutrition_total"] == {
        "calories": 1301,
        "protein": 64.5,
        "fat": 41,
        "carbohydrates": 161.5,
        "sodium": 1800,
    }
    assert data_of(await setup.client.get(f"{_ROOT}/sessions/{meal}/cart", headers=setup.headers)) == cart


async def test_set_cart_item_given_cutoff_before_hold_end_will_cap_expiry_at_cutoff(cart_setup: CartSetup) -> None:
    cutoff = now_utc() + timedelta(minutes=10)
    meal = await cart_setup.meal(cutoff=cutoff)
    item, _ = await cart_setup.item(meal)
    cart = data_of(await cart_setup.put(meal, item, 1))
    assert expiry(cart["expires_at"]) == cutoff


async def test_set_cart_item_given_active_cart_will_keep_expiry(cart_setup: CartSetup) -> None:
    setup = cart_setup
    meal = await setup.meal()
    first, _ = await setup.item(meal)
    second, _ = await setup.item(meal)
    expires_at = now_utc() + timedelta(minutes=5)
    cart_id = await setup.seed(meal, {first: 1}, expires_at=expires_at)
    for item_id, quantity in [(first, 2), (second, 1), (first, 1)]:
        cart = data_of(await setup.put(meal, item_id, quantity))
        assert (cart["id"], expiry(cart["expires_at"])) == (cart_id, expires_at)


async def test_set_cart_item_given_last_item_removed_will_end_cart(cart_setup: CartSetup) -> None:
    setup = cart_setup
    meal = await setup.meal()
    item, _ = await setup.item(meal)
    old_expiry = now_utc() + timedelta(minutes=5)
    old_id = await setup.seed(meal, {item: 1}, expires_at=old_expiry)
    assert data_of(await setup.put(meal, item, 0)) is None
    assert (await setup.snapshot(old_id))[0] == CartStatus.ABANDONED
    fresh = data_of(await setup.put(meal, item, 1))
    assert fresh["id"] != old_id
    assert expiry(fresh["expires_at"]) > old_expiry


async def test_set_cart_item_given_expired_cart_will_abandon_and_create_new_cart(cart_setup: CartSetup) -> None:
    setup = cart_setup
    meal = await setup.meal()
    item, _ = await setup.item(meal, capacity=5)
    old_id = await setup.seed(meal, {item: 3}, expires_at=now_utc() - timedelta(seconds=1))
    assert data_of(await setup.client.get(f"{_ROOT}/sessions/{meal}/cart", headers=setup.headers)) is None
    menu = data_of(await setup.client.get(f"{_ROOT}/sessions/{meal}", headers=setup.headers))
    assert menu["items"][0]["available_qty"] == 5
    assert (await setup.snapshot(old_id))[0] == CartStatus.ACTIVE
    fresh = data_of(await setup.put(meal, item, 1))
    assert fresh["id"] != old_id
    assert (fresh["total_quantity"], (await setup.snapshot(old_id))[0]) == (1, CartStatus.ABANDONED)


async def test_set_cart_item_given_unchanged_quantity_will_not_write(cart_setup: CartSetup) -> None:
    setup = cart_setup
    meal = await setup.meal()
    item, _ = await setup.item(meal)
    empty = data_of(await setup.put(meal, item, 0))
    assert empty is None
    assert data_of(await setup.client.get(f"{_ROOT}/carts", headers=setup.headers))["active_cart_count"] == 0
    cart_id = await setup.seed(meal, {item: 2})
    before = await setup.snapshot(cart_id)
    cart = data_of(await setup.put(meal, item, 2))
    assert cart["id"] == cart_id
    assert await setup.snapshot(cart_id) == before
    other, _ = await setup.item(meal)
    data_of(await setup.put(meal, other, 0))
    assert await setup.snapshot(cart_id) == before


@pytest.mark.parametrize("payload", [{"quantity": -1}, {"quantity": 100}, {"quantity": 1.5}, {"quantity": None}, {}])
async def test_set_cart_item_given_invalid_quantity_will_return_422(
    cart_setup: CartSetup, payload: dict[str, Any]
) -> None:
    response = await cart_setup.client.put(f"{_ROOT}/sessions/1/cart/items/1", headers=cart_setup.headers, json=payload)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("kind", ["draft", "cancelled", "deleted", "missing"])
async def test_cart_given_hidden_session_will_return_404(cart_setup: CartSetup, kind: str) -> None:
    if kind == "missing":
        meal = 2_000_000_000
    elif kind == "deleted":
        meal = await cart_setup.meal(deleted_at=now_utc())
    else:
        status = MealSessionStatus.DRAFT if kind == "draft" else MealSessionStatus.CANCELLED
        meal = await cart_setup.meal(status=status)
    expected = "訂購餐次不存在或未開放"
    assert_error(await cart_setup.put(meal, 123, 0), 404, expected)
    assert_error(
        await cart_setup.client.get(f"{_ROOT}/sessions/{meal}/cart", headers=cart_setup.headers), 404, expected
    )


@pytest.mark.parametrize("kind", ["missing", "other_session", "deleted"])
async def test_set_cart_item_given_item_not_in_session_will_return_404(cart_setup: CartSetup, kind: str) -> None:
    meal = await cart_setup.meal()
    if kind == "missing":
        item = 2_000_000_000
    elif kind == "other_session":
        item, _ = await cart_setup.item(await cart_setup.meal(day=4))
    else:
        item, _ = await cart_setup.item(meal, deleted=True)
    assert_error(await cart_setup.put(meal, item, 0), 404, "這道菜色不在此訂購餐次中")


@pytest.mark.parametrize("closed", [True, False])
async def test_set_cart_item_given_session_not_accepting_will_reject_increase_only(
    cart_setup: CartSetup, closed: bool
) -> None:
    setup = cart_setup
    if closed:
        meal = await setup.meal(status=MealSessionStatus.CLOSED)
    else:
        meal = await setup.meal(day=-1)
    item, _ = await setup.item(meal)
    await setup.seed(meal, {item: 2})
    assert_error(await setup.put(meal, item, 3), 409, "本餐次已停止接單")
    assert data_of(await setup.put(meal, item, 1))["total_quantity"] == 1


async def test_set_cart_item_given_item_stopped_will_reject_increase_only(cart_setup: CartSetup) -> None:
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal, open_for_new=False)
    await cart_setup.seed(meal, {item: 2})
    assert_error(await cart_setup.put(meal, item, 3), 409, "這道菜已停止供應")
    assert data_of(await cart_setup.put(meal, item, 1))["total_quantity"] == 1


async def test_set_cart_item_given_inactive_menu_item_will_succeed(cart_setup: CartSetup) -> None:
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal, active=False)
    assert data_of(await cart_setup.put(meal, item, 1))["total_quantity"] == 1


async def test_set_cart_item_given_insufficient_availability_will_return_409(cart_setup: CartSetup) -> None:
    setup = cart_setup
    meal = await setup.meal()
    item, _ = await setup.item(meal, capacity=5, sold=1)
    other, _ = await setup.user()
    expired, _ = await setup.user()
    await setup.seed(meal, {item: 3}, user_id=other)
    await setup.seed(meal, {item: 4}, user_id=expired, expires_at=now_utc() - timedelta(seconds=1))
    assert_error(await setup.put(meal, item, 2), 409, "可用量不足，目前最多可選 1 份")
    assert data_of(await setup.put(meal, item, 1))["total_quantity"] == 1


async def test_set_cart_item_given_cart_limit_reached_will_return_409(cart_setup: CartSetup) -> None:
    setup = cart_setup
    await setup.settings(max_active_carts_per_user=2)
    first = await setup.meal(3)
    second = await setup.meal(4)
    third = await setup.meal(5)
    expired = await setup.meal(6)
    first_item, _ = await setup.item(first)
    second_item, _ = await setup.item(second)
    third_item, _ = await setup.item(third)
    expired_item, _ = await setup.item(expired)
    await setup.seed(first, {first_item: 1})
    await setup.seed(second, {second_item: 1})
    await setup.seed(expired, {expired_item: 1}, expires_at=now_utc() - timedelta(seconds=1))
    assert_error(await setup.put(third, third_item, 1), 409, "最多只能同時保留 2 台購物車")
    assert data_of(await setup.put(first, first_item, 2))["total_quantity"] == 2


async def test_set_cart_item_given_quantity_limit_reached_will_return_409(cart_setup: CartSetup) -> None:
    setup = cart_setup
    await setup.settings(max_cart_quantity_per_user=10)
    first = await setup.meal(3)
    second = await setup.meal(4)
    first_item, _ = await setup.item(first)
    second_item, _ = await setup.item(second)
    await setup.seed(first, {first_item: 6})
    assert_error(await setup.put(second, second_item, 5), 409, "所有購物車合計最多 10 份")
    assert data_of(await setup.put(second, second_item, 4))["total_quantity"] == 4


async def test_set_cart_item_given_lowered_limits_will_allow_decrease_only(cart_setup: CartSetup) -> None:
    setup = cart_setup
    first, second, third = await setup.meal(3), await setup.meal(4), await setup.meal(5)
    first_item, _ = await setup.item(first)
    second_item, _ = await setup.item(second)
    third_item, _ = await setup.item(third)
    await setup.seed(first, {first_item: 4})
    await setup.seed(second, {second_item: 4})
    await setup.settings(max_active_carts_per_user=1, max_cart_quantity_per_user=5)
    assert data_of(await setup.put(first, first_item, 3))["total_quantity"] == 3
    assert_error(await setup.put(first, first_item, 4), 409, "所有購物車合計最多 5 份")
    assert_error(await setup.put(third, third_item, 1), 409, "最多只能同時保留 1 台購物車")


async def test_get_cart_given_items_will_return_lines_and_totals(cart_setup: CartSetup) -> None:
    setup = cart_setup
    meal = await setup.meal()
    first, _ = await setup.item(meal)
    second, _ = await setup.item(meal)
    third, _ = await setup.item(meal)
    await setup.seed(meal, {third: 1, first: 2, second: 3})
    cart = data_of(await setup.client.get(f"{_ROOT}/sessions/{meal}/cart", headers=setup.headers))
    assert [line["meal_session_item_id"] for line in cart["items"]] == [first, second, third]
    assert [line["subtotal"] for line in cart["items"]] == [240, 360, 120]
    assert (cart["total_quantity"], cart["total_amount"]) == (6, 720)
    assert cart["nutrition_total"] == {
        "calories": 3903,
        "protein": 193.5,
        "fat": 123,
        "carbohydrates": 484.5,
        "sodium": 5400,
    }


async def test_get_cart_given_other_users_cart_will_return_null(cart_setup: CartSetup) -> None:
    meal = await cart_setup.meal()
    item, _ = await cart_setup.item(meal)
    other, _ = await cart_setup.user()
    await cart_setup.seed(meal, {item: 1}, user_id=other)
    assert data_of(await cart_setup.client.get(f"{_ROOT}/sessions/{meal}/cart", headers=cart_setup.headers)) is None


async def test_list_my_carts_given_mixed_carts_will_return_only_my_active_carts(cart_setup: CartSetup) -> None:
    setup = cart_setup
    later, earlier = await setup.meal(4), await setup.meal(3)
    expired, abandoned = await setup.meal(5), await setup.meal(6)
    later_item, _ = await setup.item(later)
    earlier_item, _ = await setup.item(earlier)
    expired_item, _ = await setup.item(expired)
    abandoned_item, _ = await setup.item(abandoned)
    other, _ = await setup.user()
    later_cart = await setup.seed(later, {later_item: 2})
    earlier_cart = await setup.seed(earlier, {earlier_item: 3})
    await setup.seed(expired, {expired_item: 5}, expires_at=now_utc() - timedelta(seconds=1))
    await setup.seed(abandoned, {abandoned_item: 5}, status=CartStatus.ABANDONED)
    await setup.seed(earlier, {earlier_item: 2}, user_id=other)
    result = data_of(await setup.client.get(f"{_ROOT}/carts", headers=setup.headers))
    assert [cart["id"] for cart in result["carts"]] == [earlier_cart, later_cart]
    assert (result["active_cart_count"], result["total_quantity"]) == (2, 5)
    assert (result["max_active_carts"], result["max_total_quantity"]) == (3, 10)
