"""Catalog Import 規劃（純函式）：身分、連結、名稱衝突、更新規則與來源欄位邊界。"""

from decimal import Decimal
from typing import Any

import pytest

from app.features.nutrition.labels import build_source_label
from app.features.nutrition.models import FoodItem
from app.features.nutrition.schemas.food_import_schema import FoodImportItem, FoodImportRequest, FoodImportStatus
from app.features.nutrition.use_cases._food_import_plan import (
    ImportContext,
    PlannedItem,
    plan_fork_updates,
    plan_import,
)
from app.shared.constants import Allergen
from tests.utility.factory import build_food_item, build_food_vendor_item

pytestmark = pytest.mark.unit

_VENDOR_ID = 7
_OTHER_VENDOR_ID = 8
_CATEGORY_IDS = {"rice_roll": 11, "beverage": 12}
_ADMIN_ID = 1


def _item(**overrides: Any) -> FoodImportItem:
    data: dict[str, Any] = {
        "vendor_product_code": "0558422",
        "manufacturer": "屏榮食品",
        "name": "鹽蔥燒肉飯糰",
        "category_code": "rice_roll",
        "serving_amount": 100,
        "serving_unit": "公克",
        "total_servings": 1,
        "calories": 100,
        "protein": 1,
        "fat": 1,
        "carbohydrates": 1,
    }
    return FoodImportItem.model_validate(data | overrides)


def _food(
    *, food_id: int = 99, code: str | None = "0558422", vendor_id: int = _VENDOR_ID, **overrides: Any
) -> FoodItem:
    """已存在的 Public root，帶一筆廠商關聯。"""
    fields: dict[str, Any] = {"id": food_id, "name": "鹽蔥燒肉飯糰", "category_id": 11, "manufacturer": "屏榮食品"}
    food = build_food_item(**(fields | overrides))
    food.vendor_items = [build_food_vendor_item(vendor_id=vendor_id, food_item_id=food_id, vendor_product_code=code)]
    return food


def _plan(
    items: list[FoodImportItem],
    *,
    vendor_roots: list[FoodItem] | None = None,
    name_roots: list[FoodItem] | None = None,
    targets: list[FoodItem] | None = None,
    **options: Any,
) -> list[PlannedItem]:
    request = FoodImportRequest(vendor_code="family_mart", items=items, **options)
    ctx = ImportContext(
        vendor_id=_VENDOR_ID,
        category_ids=_CATEGORY_IDS,
        vendor_roots=vendor_roots or [],
        name_roots=name_roots if name_roots is not None else (vendor_roots or []),
        link_targets={food.id: food for food in targets or []},
        admin_user_id=_ADMIN_ID,
    )
    return plan_import(request, ctx)


def test_plan_import_given_new_item_will_create_row_and_listing_owned_by_admin() -> None:
    planned = _plan([_item(allergens=[Allergen.MILK, Allergen.EGG], vendor_category_raw="壽司手卷飯糰")])

    row = planned[0].new_row
    assert planned[0].status is FoodImportStatus.CREATED
    assert row is not None
    assert (row["category_id"], row["creator_id"], row["last_editor_id"]) == (11, _ADMIN_ID, None)
    assert (row["is_public"], row["parent_id"], row["allergens"]) == (True, None, ["milk", "egg"])
    assert "vendor_id" not in row
    assert planned[0].listing_row == {
        "food_item_id": None,
        "vendor_id": _VENDOR_ID,
        "vendor_product_code": "0558422",
        "vendor_category_raw": "壽司手卷飯糰",
    }


def test_plan_import_given_unknown_category_will_fail_that_item_only() -> None:
    planned = _plan([_item(), _item(vendor_product_code="2", name="別的", category_code="nope")])

    assert [p.status for p in planned] == [FoodImportStatus.CREATED, FoodImportStatus.FAILED]
    assert planned[1].reason is not None
    assert "nope" in planned[1].reason


def test_plan_import_given_duplicate_identity_in_batch_will_fail_second() -> None:
    planned = _plan([_item(), _item(name="另一個名字")])

    assert [p.status for p in planned] == [FoodImportStatus.CREATED, FoodImportStatus.FAILED]
    assert planned[1].reason == "批次內商品代碼重複"


def test_plan_import_given_same_code_but_different_manufacturer_will_still_be_one_identity() -> None:
    planned = _plan([_item(), _item(manufacturer="晉欣食品", name="鹽蔥燒肉飯糰（晉欣）")])

    assert [p.status for p in planned] == [FoodImportStatus.CREATED, FoodImportStatus.FAILED]
    assert planned[1].reason == "批次內商品代碼重複"


def test_plan_import_given_existing_code_with_other_manufacturer_will_still_find_it() -> None:
    planned = _plan([_item(manufacturer="完全不同的公司", calories=999)], vendor_roots=[_food()], on_existing="update")

    assert planned[0].status is FoodImportStatus.UPDATED
    assert "manufacturer" not in planned[0].changes


def test_plan_import_given_same_name_in_batch_will_fail_second_with_hint() -> None:
    planned = _plan([_item(), _item(vendor_product_code="2")])

    assert planned[1].status is FoodImportStatus.FAILED
    assert planned[1].reason is not None
    assert "加上區分用的註記" in planned[1].reason


def test_plan_import_given_name_clash_with_any_vendors_food_will_fail_with_food_id() -> None:
    other_vendor_food = _food(food_id=5, code="X", vendor_id=_OTHER_VENDOR_ID, manufacturer=None)

    planned = _plan([_item()], name_roots=[other_vendor_food])

    assert planned[0].status is FoodImportStatus.FAILED
    assert planned[0].reason is not None
    assert "id=5" in planned[0].reason
    assert "link_to_food_item_id" in planned[0].reason


def test_plan_import_given_link_to_existing_food_will_only_add_listing() -> None:
    target = _food(food_id=5, code="OTHER", vendor_id=_OTHER_VENDOR_ID)

    planned = _plan(
        [_item(link_to_food_item_id=5, name="完全不同的名字", calories=999)], targets=[target], name_roots=[]
    )

    assert planned[0].status is FoodImportStatus.LINKED
    assert planned[0].new_row is None
    assert planned[0].listing_row == {
        "food_item_id": 5,
        "vendor_id": _VENDOR_ID,
        "vendor_product_code": "0558422",
        "vendor_category_raw": None,
    }
    assert planned[0].changes == {}


def test_plan_import_given_link_target_missing_will_fail() -> None:
    planned = _plan([_item(link_to_food_item_id=404)])

    assert planned[0].status is FoodImportStatus.FAILED
    assert planned[0].reason is not None
    assert "404" in planned[0].reason


def test_plan_import_given_target_already_linked_to_this_vendor_will_fail() -> None:
    target = _food(food_id=5, code="DIFFERENT", vendor_id=_VENDOR_ID)

    planned = _plan([_item(link_to_food_item_id=5)], targets=[target], vendor_roots=[], name_roots=[])

    assert planned[0].status is FoodImportStatus.FAILED
    assert planned[0].reason is not None
    assert "已有其他商品代碼" in planned[0].reason


def test_plan_import_given_target_with_codeless_listing_at_this_vendor_will_adopt_it() -> None:
    manual = _food(food_id=5, code=None, manufacturer=None)

    planned = _plan(
        [_item(link_to_food_item_id=5, vendor_category_raw="壽司手卷飯糰")], targets=[manual], name_roots=[]
    )

    assert planned[0].status is FoodImportStatus.LINKED
    assert planned[0].listing_row is None
    assert planned[0].listing is manual.vendor_items[0]
    assert planned[0].listing_changes == {"vendor_product_code": "0558422", "vendor_category_raw": "壽司手卷飯糰"}


def test_plan_import_given_target_already_holding_same_code_at_this_vendor_will_skip_as_linked() -> None:
    adopted = _food(food_id=5, code="0558422", manufacturer=None)

    planned = _plan([_item(link_to_food_item_id=5)], targets=[adopted], name_roots=[])

    assert planned[0].status is FoodImportStatus.SKIPPED
    assert planned[0].reason == "已連結"


def test_plan_import_given_two_links_to_same_target_will_fail_second() -> None:
    target = _food(food_id=5, code="OTHER", vendor_id=_OTHER_VENDOR_ID)
    items = [_item(link_to_food_item_id=5), _item(vendor_product_code="2", link_to_food_item_id=5)]

    planned = _plan(items, targets=[target], name_roots=[])

    assert [p.status for p in planned] == [FoodImportStatus.LINKED, FoodImportStatus.FAILED]


def test_plan_import_given_link_when_identity_already_linked_to_same_food_will_skip() -> None:
    food = _food(food_id=5)

    planned = _plan([_item(link_to_food_item_id=5)], vendor_roots=[food], targets=[food])

    assert planned[0].status is FoodImportStatus.SKIPPED
    assert planned[0].reason == "已連結"


def test_plan_import_given_link_when_identity_belongs_to_other_food_will_fail() -> None:
    owner = _food(food_id=5)
    target = _food(food_id=6, code="ELSEWHERE", vendor_id=_OTHER_VENDOR_ID)

    planned = _plan([_item(link_to_food_item_id=6)], vendor_roots=[owner], targets=[target])

    assert planned[0].status is FoodImportStatus.FAILED
    assert planned[0].reason is not None
    assert "id=5" in planned[0].reason


def test_plan_import_given_existing_identity_and_skip_will_not_touch_it() -> None:
    planned = _plan([_item(calories=999)], vendor_roots=[_food()])

    assert planned[0].status is FoodImportStatus.SKIPPED
    assert planned[0].changes == {}


def test_plan_import_given_update_and_never_edited_will_change_source_fields_only() -> None:
    planned = _plan(
        [_item(name="全家改了名字", calories=250, caffeine=12)], vendor_roots=[_food()], on_existing="update"
    )

    assert planned[0].status is FoodImportStatus.UPDATED
    assert planned[0].changes == {"calories": Decimal("250.0"), "caffeine": Decimal("12.00")}
    assert not {"name", "brand", "description", "manufacturer"} & planned[0].changes.keys()


def test_plan_import_given_update_with_new_vendor_category_raw_will_change_listing_only() -> None:
    planned = _plan([_item(vendor_category_raw="點心零食")], vendor_roots=[_food()], on_existing="update")

    assert planned[0].status is FoodImportStatus.UPDATED
    assert planned[0].changes == {}
    assert planned[0].listing_changes == {"vendor_category_raw": "點心零食"}


def test_plan_import_given_update_and_human_edited_will_skip_unless_include_edited() -> None:
    edited = _food(last_editor_id=3)

    skipped = _plan([_item(calories=250)], vendor_roots=[edited], on_existing="update")
    forced = _plan([_item(calories=250)], vendor_roots=[edited], on_existing="update", include_edited=True)

    assert skipped[0].status is FoodImportStatus.SKIPPED
    assert skipped[0].reason == "已被人工編輯，未覆蓋"
    assert forced[0].status is FoodImportStatus.UPDATED


def test_plan_import_given_update_with_identical_values_will_skip_as_no_difference() -> None:
    planned = _plan([_item()], vendor_roots=[_food()], on_existing="update")

    assert planned[0].status is FoodImportStatus.SKIPPED
    assert planned[0].reason == "無差異"


def test_plan_import_given_empty_allergens_over_unknown_will_update_to_empty_list() -> None:
    planned = _plan([_item(allergens=[])], vendor_roots=[_food()], on_existing="update")

    assert planned[0].status is FoodImportStatus.UPDATED
    assert planned[0].changes == {"allergens": []}


@pytest.mark.parametrize(
    ("vendor_names", "brand", "expected"),
    [
        (["全家"], "洪師父", "全家｜洪師父"),
        (["麥當勞"], "麥當勞", "麥當勞"),
        (["Costco"], "costco", "Costco"),
        (["全家"], None, "全家"),
        ([], "桂格", "桂格"),
        ([], None, None),
        ([""], "", None),
        (["全家", "7-11"], "統一", "全家、7-11｜統一"),
        (["全家", "7-11", "全聯"], "統一", "全家、7-11 等3家｜統一"),
        (["全家", "7-11"], None, "全家、7-11"),
        (["全家", "全家"], "統一", "全家｜統一"),
    ],
)
def test_build_source_label_given_vendors_and_brand_will_apply_display_rule(
    vendor_names: list[str], brand: str | None, expected: str | None
) -> None:
    assert build_source_label(vendor_names, brand) == expected


def test_plan_import_given_link_with_update_will_also_change_source_fields_but_not_name() -> None:
    target = _food(food_id=5, code=None, manufacturer=None, last_editor_id=3)

    planned = _plan(
        [_item(link_to_food_item_id=5, name="全家正式名稱", calories=250)],
        targets=[target],
        name_roots=[],
        on_existing="update",
        include_edited=True,
    )

    assert planned[0].status is FoodImportStatus.LINKED
    assert planned[0].changes == {"calories": Decimal("250.0")}
    assert planned[0].listing_changes == {"vendor_product_code": "0558422", "vendor_category_raw": None}


def test_plan_import_given_link_with_update_on_edited_food_without_include_edited_will_link_only() -> None:
    target = _food(food_id=5, code=None, manufacturer=None, last_editor_id=3)

    planned = _plan(
        [_item(link_to_food_item_id=5, calories=250)], targets=[target], name_roots=[], on_existing="update"
    )

    assert planned[0].status is FoodImportStatus.LINKED
    assert planned[0].changes == {}
    assert planned[0].reason is not None
    assert "營養素未覆蓋" in planned[0].reason


def test_plan_import_given_already_linked_with_update_will_refresh_source_fields() -> None:
    linked = _food(food_id=5, code="0558422", manufacturer=None)

    planned = _plan(
        [_item(link_to_food_item_id=5, calories=250)], vendor_roots=[linked], targets=[linked], on_existing="update"
    )

    assert planned[0].status is FoodImportStatus.UPDATED
    assert planned[0].changes == {"calories": Decimal("250.0")}


def _fork_of(root: FoodItem, **overrides: Any) -> FoodItem:
    """某個 Public root 的 Private Fork，預設與 root 的數值相同。"""
    fields: dict[str, Any] = {
        "id": root.id + 1000,
        "name": root.name,
        "category_id": root.category_id,
        "calories": root.calories,
        "is_public": False,
        "parent_id": root.id,
    }
    return build_food_item(**(fields | overrides))


def _updating_plan(root: FoodItem, **item_overrides: Any) -> PlannedItem:
    return _plan([_item(**item_overrides)], vendor_roots=[root], on_existing="update")[0]


def test_plan_fork_updates_given_untouched_fork_will_follow_every_changed_field() -> None:
    root = _food(food_id=5)
    fork = _fork_of(root)
    plan = _updating_plan(root, calories=250, protein=9)

    plan_fork_updates([plan], [fork])

    assert plan.fork_changes == [(fork, {"calories": Decimal("250.0"), "protein": Decimal("9.00")})]


def test_plan_fork_updates_given_customized_field_will_leave_that_field_alone() -> None:
    root = _food(food_id=5)
    fork = _fork_of(root, calories=Decimal("999.0"))
    plan = _updating_plan(root, calories=250, protein=9)

    plan_fork_updates([plan], [fork])

    assert plan.fork_changes == [(fork, {"protein": Decimal("9.00")})]


def test_plan_fork_updates_given_fully_customized_fork_will_not_touch_it() -> None:
    root = _food(food_id=5)
    fork = _fork_of(root, calories=Decimal("999.0"))
    plan = _updating_plan(root, calories=250)

    plan_fork_updates([plan], [fork])

    assert plan.fork_changes == []


def test_plan_fork_updates_given_fork_of_other_root_will_ignore_it() -> None:
    root = _food(food_id=5)
    stranger = _fork_of(_food(food_id=6))
    plan = _updating_plan(root, calories=250)

    plan_fork_updates([plan], [stranger])

    assert plan.fork_changes == []


def test_plan_fork_updates_given_plan_without_changes_will_do_nothing() -> None:
    root = _food(food_id=5)
    plan = _updating_plan(root)

    plan_fork_updates([plan], [_fork_of(root)])

    assert plan.fork_changes == []


def test_plan_import_given_update_brand_will_rename_and_set_brand_even_when_nutrition_same() -> None:
    planned = _plan(
        [_item(name="厚奶茶", brand="義美")],
        vendor_roots=[_food(name="義美厚奶茶")],
        name_roots=[],
        on_existing="update",
        update_brand=True,
    )

    assert planned[0].status is FoodImportStatus.UPDATED
    assert planned[0].changes == {"name": "厚奶茶", "brand": "義美"}


def test_plan_import_given_update_brand_without_flag_will_leave_name_and_brand_alone() -> None:
    planned = _plan([_item(name="厚奶茶", brand="義美")], vendor_roots=[_food(name="義美厚奶茶")], on_existing="update")

    assert planned[0].status is FoodImportStatus.SKIPPED
    assert planned[0].changes == {}


def test_plan_import_given_update_brand_clashing_with_other_food_will_fail() -> None:
    other = _food(food_id=5, name="厚奶茶", brand="義美", code=None)

    planned = _plan(
        [_item(name="厚奶茶", brand="義美")],
        vendor_roots=[_food(name="義美厚奶茶")],
        name_roots=[other],
        on_existing="update",
        update_brand=True,
    )

    assert planned[0].status is FoodImportStatus.FAILED
    assert "id=5" in (planned[0].reason or "")


def test_plan_import_given_update_brand_on_edited_food_without_include_edited_will_not_rename() -> None:
    planned = _plan(
        [_item(name="厚奶茶", brand="義美")],
        vendor_roots=[_food(name="義美厚奶茶", last_editor_id=3)],
        on_existing="update",
        update_brand=True,
    )

    assert planned[0].status is FoodImportStatus.SKIPPED
    assert planned[0].changes == {}


def test_plan_import_given_update_brand_and_item_without_brand_will_not_touch_name() -> None:
    planned = _plan(
        [_item(name="厚奶茶")], vendor_roots=[_food(name="義美厚奶茶")], on_existing="update", update_brand=True
    )

    assert "name" not in planned[0].changes


@pytest.mark.parametrize("flag", ["update_forks", "include_edited", "update_brand"])
def test_import_request_given_update_flags_without_update_mode_will_be_rejected(flag: str) -> None:
    payload: dict[str, Any] = {"vendor_code": "family_mart", "items": [_item()], flag: True}

    with pytest.raises(ValueError, match="on_existing=update"):
        FoodImportRequest.model_validate(payload)
