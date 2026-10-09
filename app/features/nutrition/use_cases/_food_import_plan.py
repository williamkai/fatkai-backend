"""匯入規劃：純函式，只比對與分類，不碰資料庫；Use Case 依規劃結果一次寫入。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from app.features.nutrition.models import FoodItem, FoodVendorItem
from app.features.nutrition.schemas.food_import_schema import FoodImportItem, FoodImportRequest, FoodImportStatus
from app.features.nutrition.utils import normalize_food_nutrients

# 來源擁有、重新匯入時可更新的食物欄位；name、description、brand 由人工維護，只有明確指定 update_brand 才改 name＋brand
SOURCE_OWNED_FIELDS: tuple[str, ...] = (
    "category_id",
    "serving_amount",
    "serving_unit",
    "total_servings",
    "calories",
    "protein",
    "fat",
    "saturated_fat",
    "trans_fat",
    "carbohydrates",
    "sugar",
    "fiber",
    "sodium",
    "caffeine",
    "allergens",
    "external_image_url",
)

_NO_DIFF_REASON = "無差異"

type IdentityKey = str
type NameKey = tuple[str, str]


@dataclass
class ImportContext:
    """規劃所需的資料庫快照（皆為一次查詢取得的有界集合）。"""

    vendor_id: int
    category_ids: Mapping[str, int]
    vendor_roots: Sequence[FoodItem]
    """在此廠商買得到的 Public root（含 vendor_items）。"""
    name_roots: Sequence[FoodItem]
    """名稱（不分大小寫）與本批任一項目相同的 Public root，用於全站名稱衝突檢查。"""
    link_targets: Mapping[int, FoodItem]
    """本批 link_to_food_item_id 指到的 Public root（含 vendor_items）。"""
    admin_user_id: int


@dataclass
class PlannedItem:
    """單筆項目的處理規劃。"""

    index: int
    item: FoodImportItem
    status: FoodImportStatus
    reason: str | None = None
    food: FoodItem | None = None
    changes: dict[str, Any] = field(default_factory=dict)
    new_row: dict[str, Any] | None = None
    listing_row: dict[str, Any] | None = None
    """要新增的廠商關聯；新建食物時 food_item_id 在寫入後才補上。"""
    listing: FoodVendorItem | None = None
    listing_changes: dict[str, Any] = field(default_factory=dict)
    fork_changes: list[tuple[FoodItem, dict[str, Any]]] = field(default_factory=list)
    """要一併更新的 Private Fork 與各自的欄位變更（需 update_forks）。"""


def plan_fork_updates(planned: Sequence[PlannedItem], forks: Sequence[FoodItem]) -> None:
    """把公開食物的欄位變更套用到它的 Private Fork，並寫回各項目的 fork_changes。

    逐欄位判斷：Fork 該欄位的值仍等於「更新前的公開值」才跟著改；使用者自己調整過的欄位不動。
    必須在公開食物實際被改寫之前呼叫，才取得到更新前的值。
    """
    by_parent: dict[int, list[FoodItem]] = {}
    for fork in forks:
        if fork.parent_id is not None:
            by_parent.setdefault(fork.parent_id, []).append(fork)
    for plan in planned:
        if plan.food is None or not plan.changes:
            continue
        for fork in by_parent.get(plan.food.id, []):
            untouched = {
                name: value for name, value in plan.changes.items() if getattr(fork, name) == getattr(plan.food, name)
            }
            if untouched:
                plan.fork_changes.append((fork, untouched))


def identity_key(vendor_product_code: str) -> IdentityKey:
    """身分鍵：廠商（隱含於情境）＋商品代碼，與資料庫唯一索引一致；製造商只是資訊，不參與身分。"""
    return vendor_product_code


def name_key(name: str, brand: str | None) -> NameKey:
    """名稱鍵：與資料庫唯一索引一致（不分大小寫、品牌 NULL 視為空字串）。"""
    return name.lower(), (brand or "").lower()


class _NameRegistry:
    """名稱登記簿：既有 Public root 加上本批已預定新建的名稱。"""

    def __init__(self, existing_roots: Sequence[FoodItem]) -> None:
        self._existing = {name_key(f.name, f.brand): f for f in existing_roots}
        self._claimed: set[NameKey] = set()

    def claim(self, key: NameKey) -> str | None:
        """登記一個新名稱；衝突時回傳原因，成功回傳 None。"""
        if (clash := self._existing.get(key)) is not None:
            return f"與既有食物（id={clash.id}）同名同品牌，請改名、排除，或用 link_to_food_item_id 連結它"
        if key in self._claimed:
            return "批次內名稱重複，請為其中一筆加上區分用的註記"
        self._claimed.add(key)
        return None

    def rename(self, food: FoodItem, key: NameKey) -> str | None:
        """既有食物改成新的名稱鍵；撞到「別的」既有食物或本批已預定的名稱則回傳原因。"""
        if (clash := self._existing.get(key)) is not None and clash.id != food.id:
            return f"改名後與既有食物（id={clash.id}）同名同品牌，請改名或排除"
        if key in self._claimed:
            return "改名後與本批其他項目名稱重複"
        self._claimed.add(key)
        return None


def plan_import(request: FoodImportRequest, ctx: ImportContext) -> list[PlannedItem]:
    """逐筆判斷 created / linked / updated / skipped / failed；整批是否寫入由呼叫端決定。"""
    listings = _index_vendor_listings(ctx)
    names = _NameRegistry(ctx.name_roots)
    seen_identity: set[IdentityKey] = set()
    linked_targets: set[int] = set()
    planned: list[PlannedItem] = []
    for index, item in enumerate(request.items):
        key = identity_key(item.vendor_product_code)
        if key in seen_identity:
            planned.append(_fail(index, item, "批次內商品代碼重複"))
            continue
        seen_identity.add(key)
        if item.category_code not in ctx.category_ids:
            planned.append(_fail(index, item, f"找不到啟用中的分類：{item.category_code}"))
        elif item.link_to_food_item_id is not None:
            planned.append(_plan_link(index, item, ctx, listings.get(key), linked_targets, request))
        elif (found := listings.get(key)) is not None:
            planned.append(_plan_existing(index, item, found, ctx.category_ids[item.category_code], request))
        else:
            planned.append(_plan_new(index, item, ctx, names))
    if request.update_brand:
        for plan in planned:
            _apply_brand_update(plan, names, request)
    return planned


def _apply_brand_update(plan: PlannedItem, names: _NameRegistry, request: FoodImportRequest) -> None:
    """update_brand：已存在的食物改用項目的 name＋brand；人工編輯過又未指定 include_edited 的不動。

    名稱＋品牌與其他公開食物衝突時該筆失敗。無差異的項目若只有品牌／名稱不同，會升級為 updated。
    """
    food, item = plan.food, plan.item
    reworkable = plan.status in (FoodImportStatus.UPDATED, FoodImportStatus.LINKED) or (
        plan.status is FoodImportStatus.SKIPPED and plan.reason == _NO_DIFF_REASON
    )
    if food is None or not item.brand or not reworkable:
        return
    if food.last_editor_id is not None and not request.include_edited:
        return
    if (food.name, food.brand) == (item.name, item.brand):
        return
    if (reason := names.rename(food, name_key(item.name, item.brand))) is not None:
        plan.status, plan.reason, plan.changes = FoodImportStatus.FAILED, reason, {}
        return
    plan.changes |= {"name": item.name, "brand": item.brand}
    if plan.status is FoodImportStatus.SKIPPED:
        plan.status, plan.reason = FoodImportStatus.UPDATED, None


def _index_vendor_listings(ctx: ImportContext) -> dict[IdentityKey, tuple[FoodItem, FoodVendorItem]]:
    """此廠商已有商品代碼的關聯，以商品代碼為身分鍵。"""
    found: dict[IdentityKey, tuple[FoodItem, FoodVendorItem]] = {}
    for root in ctx.vendor_roots:
        for listing in root.vendor_items:
            if listing.vendor_id == ctx.vendor_id and listing.vendor_product_code:
                found[identity_key(listing.vendor_product_code)] = (root, listing)
    return found


def _fail(index: int, item: FoodImportItem, reason: str) -> PlannedItem:
    return PlannedItem(index=index, item=item, status=FoodImportStatus.FAILED, reason=reason)


def _listing_row(item: FoodImportItem, vendor_id: int, food_item_id: int | None) -> dict[str, Any]:
    return {
        "food_item_id": food_item_id,
        "vendor_id": vendor_id,
        "vendor_product_code": item.vendor_product_code,
        "vendor_category_raw": item.vendor_category_raw,
    }


def _plan_new(index: int, item: FoodImportItem, ctx: ImportContext, names: _NameRegistry) -> PlannedItem:
    if (reason := names.claim(name_key(item.name, item.brand))) is not None:
        return _fail(index, item, reason)
    row = _build_row(item, ctx.category_ids[item.category_code], ctx.admin_user_id)
    return PlannedItem(
        index=index,
        item=item,
        status=FoodImportStatus.CREATED,
        new_row=row,
        listing_row=_listing_row(item, ctx.vendor_id, None),
    )


def _link_conflict(
    target: FoodItem, found: tuple[FoodItem, FoodVendorItem] | None, linked_targets: set[int]
) -> str | None:
    """連結不成立的原因；可以連結則回傳 None。"""
    if found is not None and found[0].id != target.id:
        return f"此商品身分已屬於另一個食物（id={found[0].id}）"
    if target.id in linked_targets:
        return f"批次內重複連結同一個食物（id={target.id}）"
    return None


def _plan_link(  # noqa: PLR0913
    index: int,
    item: FoodImportItem,
    ctx: ImportContext,
    found: tuple[FoodItem, FoodVendorItem] | None,
    linked_targets: set[int],
    request: FoodImportRequest,
) -> PlannedItem:
    """連結既有食物：新增此廠商的關聯；若食物已有此廠商但尚無商品代碼的關聯（遷移留下的），則補上代碼（認領）。

    搭配 on_existing=update 時，連結的同時依更新規則把來源擁有的欄位改成來源的值（名稱仍不動）。
    """
    target = ctx.link_targets.get(item.link_to_food_item_id or 0)
    if target is None:
        return _fail(index, item, f"找不到可連結的 Public 食物（id={item.link_to_food_item_id}）")
    category_id = ctx.category_ids[item.category_code]
    mine = next((link for link in target.vendor_items if link.vendor_id == ctx.vendor_id), None)
    if mine is not None and mine.vendor_product_code is not None:
        return _plan_already_coded(index, item, (target, mine), category_id, request)
    if reason := _link_conflict(target, found, linked_targets):
        return _fail(index, item, reason)
    linked_targets.add(target.id)
    changes, note = _link_update(item, target, category_id, request)
    if mine is not None:
        listing_changes = {
            "vendor_product_code": item.vendor_product_code,
            "vendor_category_raw": item.vendor_category_raw,
        }
        return PlannedItem(
            index,
            item,
            FoodImportStatus.LINKED,
            "認領既有關聯（補上商品代碼）" + note,
            target,
            changes=changes,
            listing=mine,
            listing_changes=listing_changes,
        )
    return PlannedItem(
        index=index,
        item=item,
        status=FoodImportStatus.LINKED,
        reason=note.lstrip("；") or None,
        food=target,
        changes=changes,
        listing_row=_listing_row(item, ctx.vendor_id, target.id),
    )


def _plan_already_coded(
    index: int,
    item: FoodImportItem,
    pair: tuple[FoodItem, FoodVendorItem],
    category_id: int,
    request: FoodImportRequest,
) -> PlannedItem:
    """目標食物在此廠商已有商品代碼的關聯：同代碼視為已連結（可更新），不同代碼則失敗。"""
    target, mine = pair
    if mine.vendor_product_code != item.vendor_product_code:
        return _fail(index, item, f"食物（id={target.id}）在此廠商已有其他商品代碼的關聯")
    if request.on_existing == "update":
        return _plan_existing(index, item, pair, category_id, request)
    return PlannedItem(index, item, FoodImportStatus.SKIPPED, "已連結", target)


def _link_update(
    item: FoodImportItem, target: FoodItem, category_id: int, request: FoodImportRequest
) -> tuple[dict[str, Any], str]:
    """連結時是否同時更新來源欄位；回傳（變更內容，補充說明）。被人工編輯過又未指定 include_edited 時不更新。"""
    if request.on_existing != "update":
        return {}, ""
    if target.last_editor_id is not None and not request.include_edited:
        return {}, "；已被人工編輯，營養素未覆蓋"
    return _diff_source_fields(item, target, category_id), ""


def _plan_existing(
    index: int,
    item: FoodImportItem,
    found: tuple[FoodItem, FoodVendorItem],
    category_id: int,
    request: FoodImportRequest,
) -> PlannedItem:
    food, listing = found
    if request.on_existing == "skip":
        return PlannedItem(index, item, FoodImportStatus.SKIPPED, "已存在（on_existing=skip）", food)
    if food.last_editor_id is not None and not request.include_edited:
        return PlannedItem(index, item, FoodImportStatus.SKIPPED, "已被人工編輯，未覆蓋", food)
    changes = _diff_source_fields(item, food, category_id)
    listing_changes = (
        {"vendor_category_raw": item.vendor_category_raw}
        if listing.vendor_category_raw != item.vendor_category_raw
        else {}
    )
    if not changes and not listing_changes:
        return PlannedItem(index, item, FoodImportStatus.SKIPPED, _NO_DIFF_REASON, food)
    return PlannedItem(
        index,
        item,
        FoodImportStatus.UPDATED,
        food=food,
        changes=changes,
        listing=listing,
        listing_changes=listing_changes,
    )


def _source_values(item: FoodImportItem, category_id: int) -> dict[str, Any]:
    """匯入項目中屬於來源擁有欄位的正規化值（與資料庫儲存精度一致）。"""
    values: dict[str, Any] = {name: getattr(item, name) for name in SOURCE_OWNED_FIELDS if name != "category_id"}
    values["category_id"] = category_id
    values["allergens"] = None if item.allergens is None else [allergen.value for allergen in item.allergens]
    normalize_food_nutrients(values)
    return values


def _diff_source_fields(item: FoodImportItem, food: FoodItem, category_id: int) -> dict[str, Any]:
    values = _source_values(item, category_id)
    return {name: value for name, value in values.items() if getattr(food, name) != value}


def _build_row(item: FoodImportItem, category_id: int, admin_user_id: int) -> dict[str, Any]:
    """新建 Public root 的資料列；last_editor_id 刻意留空，匯入不算人工編輯。"""
    row = _source_values(item, category_id)
    row.update(
        {
            "name": item.name,
            "brand": item.brand,
            "manufacturer": item.manufacturer,
            "is_public": True,
            "parent_id": None,
            "creator_id": admin_user_id,
            "last_editor_id": None,
            "client_uuid": uuid4(),
        }
    )
    return row
