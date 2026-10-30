"""把全家爬蟲 JSON 轉成 Catalog Import 用的正規化匯入檔，並產出人工決策用的報告；不連接資料庫。

流程：爬蟲 JSON → 去重 → 套用人工改名 → 同名自動加註 → 與 DB 既有食物比對 → 套用人工連結 → 輸出分批匯入檔。
人工決策放在 rules/（含 rules/links.csv），不必手改 JSON；一般用 make family-build 執行。
"""

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from app.core.exceptions.base import AppExceptionError
from scripts.family_mart import paths

type Record = dict[str, Any]
type Key = str

VENDOR_CODE = "family_mart"
IMAGE_BASE_URL = "https://foodsafety.family.com.tw/product_img/"
_SIMILAR_RATIO = 0.85
_DEFAULT_BATCH_SIZE = 500
_MIN_NAME_AFTER_BRAND = 2

# 全家 CATEGORY_NAME → (系統分類 code, 顯示名稱)；與遷移檔 seed 一致，可自行調整合併方式
CATEGORY_MAP: dict[str, tuple[str, str]] = {
    "主餐麵食": ("main_meal", "主餐麵飯"),
    "現煮鍋物": ("main_meal", "主餐麵飯"),
    "壽司手卷飯糰": ("rice_roll", "飯糰壽司"),
    "三明治漢堡": ("bread_sandwich", "麵包三明治"),
    "麵包": ("bread_sandwich", "麵包三明治"),
    "一般飲料": ("beverage", "飲料"),
    "現做飲料": ("beverage", "飲料"),
    "乳製品": ("dairy", "乳製品"),
    "冰品": ("dessert", "冰品甜點"),
    "蛋糕甜品": ("dessert", "冰品甜點"),
    "點心零食": ("snack", "點心零食"),
    "小菜、滷味、湯品": ("side_dish", "小菜滷味湯品"),
    "燒烤食品": ("hot_food", "熱食"),
    "蒸箱食品": ("hot_food", "熱食"),
    "冷凍食品": ("frozen_food", "冷凍食品"),
    "營養食品": ("supplement", "營養食品"),
    "生鮮蔬果沙拉": ("fresh_salad", "生鮮蔬果沙拉"),
    "蛋品": ("egg", "蛋品"),
    "加工食品": ("processed_food", "加工食品"),
}

# 全家過敏原標示 → Allergen enum 代碼
ALLERGEN_MAP: dict[str, str] = {
    "牛奶、羊奶及其製品": "milk",
    "蛋類及其製品": "egg",
    "含麩質之穀物及其製品": "gluten",
    "大豆及其製品": "soy",
    "芝麻及其製品": "sesame",
    "堅果類、種子類及其製品": "nut_seed",
    "花生及其製品": "peanut",
    "魚類及其製品": "fish",
    "甲殼類及其製品(蝦類、蟹類)": "crustacean",
    "軟體動物類及其製品(頭足類、螺貝類)": "mollusc",
    "芒果及其製品": "mango",
    "奇異果及其製品": "kiwi",
}
_SULFITE_PREFIX = "使用亞硫酸鹽類"

_CALORIE_RE = re.compile(r"每份熱量([0-9.]+)大卡")
_SERVING_RE = re.compile(r"每份規格([0-9.]+)([^;]+);")
_PACK_RE = re.compile(r"本包裝含([0-9.]+)份")
_CAFFEINE_PER_VOLUME = re.compile(r"([0-9.]+)(?:mg|毫克)(?:\(毫克\))?(?:\+-[0-9.]+%|±[0-9.]+%)?/([0-9.]+)(?:ml|m|毫升)")
_CAFFEINE_VOLUME_FIRST = re.compile(r"每([0-9.]+)(?:ml|毫升)含([0-9.]+)(?:mg|毫克)")
_CAFFEINE_PER_CUP = re.compile(r"([0-9.]+)(?:mg|毫克)/杯")
_CAFFEINE_PLAIN = re.compile(r"([0-9.]+)(?:mg|毫克)?(?:\(毫克\))?")
_VOLUME_UNITS = ("毫升", "ml")
_BEVERAGE_CATEGORIES = frozenset({"一般飲料", "現做飲料"})
_MAX_CAFFEINE_MG_PER_100ML = 100.0  # 超過視為來源誤植（咖啡約 40 到 80）
_REQUIRED_NUMERIC_FIELDS = frozenset(
    {"serving_amount", "total_servings", "calories", "protein", "fat", "carbohydrates"}
)
_FIX_NUMERIC_FIELDS = _REQUIRED_NUMERIC_FIELDS | {"saturated_fat", "trans_fat", "sugar", "sodium", "caffeine"}
_FIX_TEXT_FIELDS = frozenset({"serving_unit", "category_code", "external_image_url", "manufacturer", "brand"})
_COMPANY_SUFFIXES = ("股份有限公司", "有限公司", "企業社", "食品工業", "食品")


_CANDIDATE_COLUMNS = [
    "vendor_product_code",
    "food_item_id",
    "confidence",
    "crawl_name",
    "db_name",
    "db_brand",
    "crawl_calories",
    "db_calories",
    "crawl_serving",
    "db_serving",
    "db_vendor",
]


class FamilyImportBuildError(AppExceptionError):
    """全家匯入檔轉換失敗。"""

    code = "FAMILY_IMPORT_BUILD_ERROR"


@dataclass
class NormalizeLog:
    """轉換過程中記錄的更正、無法確定的欄位與咖啡因換算明細。"""

    warnings: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    caffeine_rows: dict[str, Record] = field(default_factory=dict)


@dataclass(frozen=True)
class DbFood:
    """DB 既有 Public root 與其一筆廠商關聯（沒有關聯時廠商欄位為空）。"""

    id: int
    name: str
    brand: str
    calories: float
    serving_amount: float
    serving_unit: str
    manufacturer: str
    vendor_code: str
    vendor_product_code: str


@dataclass
class MatchResult:
    """與 DB 比對的結果。"""

    candidates: list[Record] = field(default_factory=list)
    clashes: dict[Key, str] = field(default_factory=dict)


def norm_name(name: str) -> str:
    """名稱正規化：全形轉半形、去空白與括號，用於重複比對。"""
    text = unicodedata.normalize("NFKC", name).lower()
    return re.sub(r"[\s()]", "", text)


def record_key(record: Record) -> Key:
    """商品身分：廠商商品代碼（製造商只是資訊，不參與身分）。"""
    return record["vendor_product_code"]


# ── 轉換 ────────────────────────────────────────────────────────────────


def map_allergens(labels: Sequence[str], cmno: str) -> list[str]:
    """過敏原中文標示轉代碼；遇到未知標示就停止，避免資料悄悄遺失。"""
    codes: list[str] = []
    for label in labels:
        code = "sulfite" if label.startswith(_SULFITE_PREFIX) else ALLERGEN_MAP.get(label)
        if code is None:
            raise FamilyImportBuildError(f"CMNO {cmno} 出現未知的過敏原標示：{label}")
        if code not in codes:
            codes.append(code)
    return codes


def parse_note(note: str, cmno: str) -> tuple[float, float, str, float]:
    """解析 NOTE → (熱量, 每份數量, 單位, 包裝份數)；缺份量規格時以 1 份代替。"""
    calorie = _CALORIE_RE.search(note)
    if calorie is None:
        raise FamilyImportBuildError(f"CMNO {cmno} 的 NOTE 沒有熱量：{note}")
    serving = _SERVING_RE.search(note)
    pack = _PACK_RE.search(note)
    return (
        float(calorie.group(1)),
        float(serving.group(1)) if serving else 1.0,
        serving.group(2) if serving else "份",
        float(pack.group(1)) if pack else 1.0,
    )


def _caffeine_trivial(raw: object) -> tuple[float | None, str | None] | None:
    """不需要解析公式的情況：空值、數字、「無」、只有符號的占位值；否則回傳 None 交給後續解析。"""
    if raw is None:
        return None, None
    if isinstance(raw, (int, float)):
        return float(raw), None
    text = unicodedata.normalize("NFKC", str(raw)).strip()
    if text == "無":
        return 0.0, None
    if not any(char.isdigit() for char in text) and set(text) <= set("-~—_/.。"):
        return None, None  # 占位值（-、--、~）代表來源沒有資料
    return None


def _caffeine_from_volume(
    match: re.Match[str], serving_amount: float, serving_unit: str, raw: object
) -> tuple[float | None, str | None]:
    first, second = Decimal(match.group(1)), Decimal(match.group(2))
    milligrams, volume = (first, second) if match.re is _CAFFEINE_PER_VOLUME else (second, first)
    if volume > 0 and milligrams / volume * 100 > _MAX_CAFFEINE_MG_PER_100ML:
        concentration = milligrams / volume * 100
        return (
            None,
            f"「{raw}」換算成每 100 毫升 {concentration:g} 毫克，數值異常（可能是來源誤植），"
            "請確認後寫入 rules/fixes.csv 修正",
        )
    if serving_unit.lower() in _VOLUME_UNITS and volume > 0:
        return float(round(milligrams * Decimal(str(serving_amount)) / volume, 2)), None
    return None, f"「{raw}」是每 {volume:g} 毫升的標示，但份量單位是「{serving_unit}」，無法換算"


def _is_per_volume(raw: object) -> bool:
    text = unicodedata.normalize("NFKC", str(raw)).lower().replace(" ", "")
    return bool(_CAFFEINE_PER_VOLUME.search(text) or _CAFFEINE_VOLUME_FIRST.search(text))


def parse_caffeine(raw: object, serving_amount: float, serving_unit: str) -> tuple[float | None, str | None]:
    """咖啡因欄位是自由文字，統一換算成「每份毫克」；無法確定時回傳 (None, 原因) 而不是猜。

    「以下／低於」的上限值照數字填入（對限制咖啡因的用途偏保守）；每 N 毫升的標示需份量單位為毫升才能換算。
    """
    if (trivial := _caffeine_trivial(raw)) is not None:
        return trivial
    text = unicodedata.normalize("NFKC", str(raw)).lower().replace(" ", "")
    if volume_match := _CAFFEINE_PER_VOLUME.search(text) or _CAFFEINE_VOLUME_FIRST.search(text):
        return _caffeine_from_volume(volume_match, serving_amount, serving_unit, raw)
    if simple := _CAFFEINE_PER_CUP.search(text) or _CAFFEINE_PLAIN.fullmatch(text):
        return float(simple.group(1)), None
    return None, f"無法解析：「{raw}」"


def _caffeine_note(raw: object, unit: str, effective_unit: str) -> str:
    if effective_unit != unit and _is_per_volume(raw):
        return f"份量單位「{unit}」在飲料類視為毫升來換算"
    return "「以下／低於」的上限值" if isinstance(raw, str) and ("以下" in raw or "低於" in raw) else ""


def normalize_product(raw: Record, log: NormalizeLog) -> Record:
    """單筆爬蟲商品轉成匯入項目（不含 link_to_food_item_id）；更正與無法確定的欄位寫入 log，不猜測。"""
    cmno = str(raw["CMNO"])
    nutrient: Record = raw["NUTRIENTS"][0]
    calories, amount, unit, packs = parse_note(str(raw["NOTE"]), cmno)
    category_name = str(raw["CATEGORY_NAME"])
    if category_name not in CATEGORY_MAP:
        raise FamilyImportBuildError(f"CMNO {cmno} 的分類 {category_name} 不在 CATEGORY_MAP")
    picture = raw.get("PROD_PIC")
    if category_name in _BEVERAGE_CATEGORIES and unit == "毫克":
        log.fixes.append(
            f"- `{cmno}` {raw['PRODNAME']}：份量單位「毫克」在飲料類應為「毫升」，已更正（{amount:g}毫升）"
        )
        unit = "毫升"
    caffeine_unit = "毫升" if category_name in _BEVERAGE_CATEGORIES and unit == "公克" else unit
    caffeine, caffeine_problem = parse_caffeine(nutrient["CAFFEINE"], amount, caffeine_unit)
    if caffeine_problem:
        log.warnings.append(f"- `{cmno}` {raw['PRODNAME']}：咖啡因{caffeine_problem}")
    if nutrient["CAFFEINE"] is not None:
        log.caffeine_rows[cmno] = {
            "raw": nutrient["CAFFEINE"],
            "note": caffeine_problem or _caffeine_note(nutrient["CAFFEINE"], unit, caffeine_unit),
        }
    return {
        "vendor_product_code": cmno,
        "manufacturer": raw.get("VEND_DESC"),
        "name": str(raw["PRODNAME"]).strip(),
        "category_code": CATEGORY_MAP[category_name][0],
        "vendor_category_raw": category_name,
        "serving_amount": amount,
        "serving_unit": unit,
        "total_servings": packs,
        "calories": calories,
        "protein": nutrient["PROTEIN"],
        "fat": nutrient["TOTALFAT"],
        "saturated_fat": nutrient["SATFAT"],
        "trans_fat": nutrient["TRANSFAT"],
        "carbohydrates": nutrient["CARBOHYDRATE"],
        "sugar": nutrient["SUGAR"],
        "sodium": nutrient["SODIUM"],
        "caffeine": caffeine,
        "allergens": map_allergens(raw.get("ANAPHY") or [], cmno),
        "external_image_url": f"{IMAGE_BASE_URL}{picture}" if picture else None,
    }


_COMPARED_FIELDS = (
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
    "sodium",
    "caffeine",
    "allergens",
    "category_code",
)


def _merge_variants(variants: list[Record]) -> Record:
    """同一個 CMNO 的多筆（常見於同集團不同登記公司）合併成一筆：

    營養素整筆取熱量最高者（對限制熱量偏保守，不拼湊不同筆的欄位）；過敏原取聯集，避免靠運氣取到標示較少的那筆。
    """
    chosen = dict(max(variants, key=lambda variant: variant["calories"]))
    union: list[str] = []
    for variant in variants:
        union.extend(code for code in variant["allergens"] if code not in union)
    chosen["allergens"] = union
    return chosen


def _describe_merge(code: str, variants: list[Record], chosen: Record) -> str | None:
    """合併前各筆在比對欄位上有差異時，產生報告行；完全相同則不報告。"""
    changed = [f for f in _COMPARED_FIELDS if len({json.dumps(v[f], ensure_ascii=False) for v in variants}) > 1]
    if not changed:
        return None
    calories = sorted({v["calories"] for v in variants})
    return (
        f"- `{code}` {chosen['name']}：{len(variants)} 筆合併，差異欄位 {', '.join(changed)}；"
        f"熱量 {' / '.join(f'{c:g}' for c in calories)} → 取 {chosen['calories']:g}"
    )


def dedupe_by_key(products: list[Record], log: NormalizeLog) -> tuple[dict[Key, Record], list[str]]:
    """依 CMNO 合併；回傳（合併後的商品，合併時有差異的報告行）。"""
    groups: dict[Key, list[Record]] = defaultdict(list)
    for product in products:
        record = normalize_product(product, log)
        groups[record_key(record)].append(record)
    kept: dict[Key, Record] = {}
    report: list[str] = []
    for code, variants in groups.items():
        kept[code] = _merge_variants(variants) if len(variants) > 1 else variants[0]
        if len(variants) > 1 and (line := _describe_merge(code, variants, kept[code])):
            report.append(line)
    return kept, report


# ── 名稱 ────────────────────────────────────────────────────────────────


def short_manufacturer(name: str | None) -> str:
    """製造商簡稱：去掉公司型態字尾，結果過短時保留原名。"""
    if not name:
        return ""
    short = name
    for suffix in _COMPANY_SUFFIXES:
        if short.endswith(suffix) and len(short) - len(suffix) >= 2:
            short = short[: -len(suffix)]
    return short


def _qualifier_candidates(record: Record) -> list[str]:
    amount = record["serving_amount"]
    serving = f"{int(amount) if float(amount).is_integer() else amount}{record['serving_unit']}"
    return [serving, short_manufacturer(record["manufacturer"]), record["vendor_product_code"]]


def qualify_names(records: dict[Key, Record], explicit: set[Key]) -> tuple[list[Record], list[str]]:
    """同名群組自動加註（份量 → 製造商簡稱 → 商品代碼，取第一個能讓群組唯一的）；回傳（被加註者，無法區分者）。"""
    groups: dict[str, list[Record]] = defaultdict(list)
    for record in records.values():
        groups[norm_name(record["name"])].append(record)
    qualified: list[Record] = []
    unresolved: list[str] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        auto = [m for m in members if record_key(m) not in explicit]
        if not _apply_first_unique_qualifier(members, auto):
            unresolved.append(f"- {members[0]['name']}：" + "、".join(f"`{m['vendor_product_code']}`" for m in members))
        else:
            qualified.extend(auto)
    return qualified, unresolved


def _apply_first_unique_qualifier(members: list[Record], auto: list[Record]) -> bool:
    for index in range(3):
        proposed = {record_key(m): m["name"] for m in members}
        for member in auto:
            qualifier = _qualifier_candidates(member)[index]
            proposed[record_key(member)] = f"{member['name']}（{qualifier}）" if qualifier else member["name"]
        if len({norm_name(name) for name in proposed.values()}) == len(members):
            for member in auto:
                member["name"] = proposed[record_key(member)]
            return True
    return False


# ── 與 DB 比對 ──────────────────────────────────────────────────────────


def load_existing(path: Path) -> list[DbFood]:
    """讀取 DB 匯出的 TSV（格式見 README）。"""
    rows: list[DbFood] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = line.split("\t")
        if len(cells) != 9:
            raise FamilyImportBuildError(f"existing TSV 欄位數應為 9：{line}")
        rows.append(DbFood(int(cells[0]), cells[1], cells[2], float(cells[3]), float(cells[4]), cells[5], *cells[6:9]))
    return rows


def _same_nutrition(record: Record, food: DbFood) -> bool:
    same_serving = (
        float(record["serving_amount"]) == food.serving_amount and record["serving_unit"] == food.serving_unit
    )
    return float(record["calories"]) == food.calories and same_serving


def _candidate_row(record: Record, food: DbFood, confidence: str) -> Record:
    return {
        "vendor_product_code": record["vendor_product_code"],
        "food_item_id": food.id,
        "confidence": confidence,
        "crawl_name": record["name"],
        "db_name": food.name,
        "db_brand": food.brand,
        "crawl_calories": record["calories"],
        "db_calories": food.calories,
        "crawl_serving": f"{record['serving_amount']}{record['serving_unit']}",
        "db_serving": f"{food.serving_amount}{food.serving_unit}",
        "db_vendor": food.vendor_code,
    }


def match_existing(records: dict[Key, Record], existing: Sequence[DbFood]) -> MatchResult:
    """已有代碼者略過；同名者列為待確認的連結候選（營養相同 high、不同 name）；名稱相近且熱量相同為 possible。"""
    result = MatchResult()
    by_name: dict[str, list[DbFood]] = defaultdict(list)
    for food in existing:
        by_name[norm_name(food.name)].append(food)
    for key, record in records.items():
        owned = [f for f in existing if f.vendor_code == VENDOR_CODE and f.vendor_product_code == key]
        if owned:  # DB 已有此全家商品代碼：匯入時依代碼自動辨識為既有食物，不需連結也不算衝突
            continue
        same_name = by_name.get(norm_name(record["name"]), [])
        if same_name:
            _classify_same_name(result, key, record, same_name)
        else:
            _collect_similar(result, record, existing)
    return result


def _classify_same_name(result: MatchResult, key: Key, record: Record, foods: list[DbFood]) -> None:
    for food in foods:
        if food.vendor_code == VENDOR_CODE and food.vendor_product_code:
            result.clashes[key] = (
                f"DB 食物 id={food.id} 已有全家其他商品代碼 `{food.vendor_product_code}`，請改名或排除"
            )
        elif _same_nutrition(record, food):
            result.candidates.append(_candidate_row(record, food, "high"))
            result.clashes.setdefault(
                key,
                f"與 DB 食物 id={food.id} 同名且營養相同，請確認是同一商品後連結"
                "（見 link-candidates.csv），或改名／排除",
            )
        else:
            result.candidates.append(_candidate_row(record, food, "name"))
            result.clashes.setdefault(
                key,
                f"與 DB 食物 id={food.id} 同名但營養或份量不同，請改名、排除，"
                "或確認是同一商品後連結（搭配 update 可改成全家數值）",
            )


def _collect_similar(result: MatchResult, record: Record, existing: Sequence[DbFood]) -> None:
    name = norm_name(record["name"])
    for food in existing:
        if (
            float(record["calories"]) == food.calories
            and SequenceMatcher(None, name, norm_name(food.name)).ratio() >= _SIMILAR_RATIO
        ):
            result.candidates.append(_candidate_row(record, food, "possible"))


# ── 人工決策檔 ──────────────────────────────────────────────────────────


def _read_csv(path: Path | None) -> list[dict[str, str]]:
    if path is None:
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def read_renames(path: Path | None) -> dict[Key, str]:
    return {r["vendor_product_code"]: r["name"] for r in _read_csv(path)}


def read_links(path: Path | None) -> dict[Key, int]:
    return {r["vendor_product_code"]: int(r["food_item_id"]) for r in _read_csv(path)}


def read_excludes(path: Path | None) -> set[str]:
    if path is None:
        return set()
    lines = (line.split("#")[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return {line for line in lines if line}


def read_fixes(path: Path | None) -> list[tuple[str, str, str]]:
    """CSV：vendor_product_code,field,value；空值代表清空（必填欄位不可清空）。"""
    rows = _read_csv(path)
    return [(r["vendor_product_code"], r["field"], r["value"]) for r in rows]


def apply_fixes(records: dict[Key, Record], fixes: list[tuple[str, str, str]]) -> list[str]:
    """套用人工修正；回傳報告行。欄位或值不合法就停止，避免悄悄略過。"""
    valid_categories = {code for code, _ in CATEGORY_MAP.values()}
    lines: list[str] = []
    for code, field_name, value in fixes:
        if code not in records:
            lines.append(f"- `{code}`：找不到這個商品，修正未套用")
            continue
        if field_name not in _FIX_NUMERIC_FIELDS | _FIX_TEXT_FIELDS:
            raise FamilyImportBuildError(f"fixes.csv 不支援欄位 {field_name}（CMNO {code}）")
        converted: Any = value or None
        if field_name in _FIX_NUMERIC_FIELDS and value:
            converted = float(value)
        if converted is None and field_name in _REQUIRED_NUMERIC_FIELDS | {"serving_unit", "category_code"}:
            raise FamilyImportBuildError(f"{field_name} 不可清空（CMNO {code}）")
        if field_name == "category_code" and converted not in valid_categories:
            raise FamilyImportBuildError(f"未知的 category_code {converted}（CMNO {code}）")
        lines.append(f"- `{code}` {records[code]['name']}：{field_name} {records[code].get(field_name)} → {converted}")
        records[code][field_name] = converted
    return lines


# ── 輸出 ────────────────────────────────────────────────────────────────


def _write_csv(path: Path, rows: list[Record], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_batches(out_dir: Path, items: list[Record], batch_size: int) -> list[Path]:
    """依 API 上限分批寫出匯入檔；先清掉舊批次，避免殘留。"""
    for old in out_dir.glob("family-import-*.json"):
        old.unlink()
    paths: list[Path] = []
    for number, start in enumerate(range(0, len(items), batch_size), start=1):
        path = out_dir / f"family-import-{number:03d}.json"
        document = {"vendor_code": VENDOR_CODE, "items": items[start : start + batch_size]}
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(path)
    return paths


def write_report(out_dir: Path, sections: dict[str, list[str]], summary: list[str]) -> None:
    body = ["# 全家匯入檢查報告", "", *summary, ""]
    for title, lines in sections.items():
        count = sum(1 for line in lines if line.startswith("- "))
        body += [f"## {title}（{count}）", "", *(lines or ["（無）"]), ""]
    (out_dir / "report.md").write_text("\n".join(body), encoding="utf-8")


@dataclass
class BuildState:
    """一次轉換的全部中間結果，供輸出與報告共用。"""

    records: dict[Key, Record]
    original_names: dict[Key, str]
    match: MatchResult
    pending: set[Key]
    differ: list[str]
    unresolved: list[str]
    links: dict[Key, int]
    log: NormalizeLog
    applied_fixes: list[str]


def _name_changes(state: BuildState) -> list[Record]:
    return [
        {
            "vendor_product_code": key,
            "name": record["name"],
            "original_name": state.original_names[key],
        }
        for key, record in state.records.items()
        if record["name"] != state.original_names[key]
    ]


def read_brands(path: Path | None) -> list[tuple[str, str]]:
    """品牌對照表 prefix,brand；長前綴優先，避免短前綴吃掉較精確的品牌。"""
    pairs = [(row["prefix"].strip(), row["brand"].strip()) for row in _read_csv(path)]
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


def apply_brands(records: list[Record], brands: list[tuple[str, str]]) -> list[str]:
    """名稱以對照表前綴開頭者補上 brand 並去掉前綴；去掉後不足 2 字的不動。回傳報告用的說明列。

    去前綴後「名稱＋品牌」若在批次內重複就停止：API 也會拒絕，先在這裡指出是哪幾筆。
    """
    notes: list[str] = []
    seen: dict[tuple[str, str], str] = {}
    for record in records:
        name = str(record["name"])
        for prefix, brand in brands:
            if not name.startswith(prefix):
                continue
            rest = name[len(prefix) :].lstrip(" 　-－:：")
            if len(rest) < _MIN_NAME_AFTER_BRAND:
                notes.append(f"- `{record['vendor_product_code']}` {name}：去掉品牌「{brand}」後名稱太短，未補品牌")
                break
            record["brand"], record["name"] = brand, rest
            break
        key = (str(record["name"]).lower(), str(record.get("brand") or "").lower())
        if key in seen:
            raise FamilyImportBuildError(
                f"品牌去前綴後撞名：{record['brand']}｜{record['name']}"
                f"（{seen[key]} 與 {record['vendor_product_code']}），"
                "請在 rules/renames.csv 指定名稱區分"
            )
        seen[key] = str(record["vendor_product_code"])
    return notes


def build(args: argparse.Namespace) -> None:
    products: list[Record] = json.loads(args.input.read_text(encoding="utf-8"))["products"]
    log = NormalizeLog()
    records, differ = dedupe_by_key(products, log)
    excluded = read_excludes(args.exclude_file)
    records = {k: r for k, r in records.items() if k not in excluded}
    applied_fixes = apply_fixes(records, read_fixes(args.fixes_file))
    original = {k: r["name"] for k, r in records.items()}
    renames = read_renames(args.rename_file)
    for key, name in renames.items():
        if key in records:
            records[key]["name"] = name
    _, unresolved = qualify_names(records, set(renames))
    match = match_existing(records, load_existing(args.existing)) if args.existing else MatchResult()
    links = read_links(args.link_file)
    for key, food_id in links.items():
        if key in records:
            records[key]["link_to_food_item_id"] = food_id
    pending = {key for key in match.clashes if key not in links}
    state = BuildState(records, original, match, pending, differ, unresolved, links, log, applied_fixes)
    ready = [dict(record) for key, record in records.items() if key not in pending]
    brand_notes = apply_brands(ready, read_brands(args.brand_file))
    log.warnings.extend(brand_notes)
    out_dir: Path = args.output_dir
    batches_dir, reports_dir = args.import_dir, out_dir / "reports"
    batches_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    batches = write_batches(batches_dir, ready, args.batch_size)
    _write_outputs(reports_dir, state)
    write_report(reports_dir, _sections(state), _summary(state, ready, batches))
    print(f"去重後 {len(records)} 筆 → 可匯入 {len(ready)} 筆（{len(batches)} 批）、待決定 {len(pending)} 筆")


_CAFFEINE_COLUMNS = ["vendor_product_code", "name", "serving", "raw", "per_serving_mg", "note"]
_PACKAGE_COLUMNS = [
    "vendor_product_code",
    "name",
    "per_serving",
    "total_servings",
    "package_total",
    "calories_per_serving",
    "calories_package",
]


def _caffeine_rows(state: BuildState) -> list[Record]:
    """咖啡因換算明細：來源原文、每份毫克與換算時的假設，供逐筆核對。"""
    rows: list[Record] = []
    for code, info in state.log.caffeine_rows.items():
        record = state.records.get(code)
        if record is None:
            continue
        rows.append(
            {
                "vendor_product_code": code,
                "name": record["name"],
                "serving": f"{record['serving_amount']:g}{record['serving_unit']}",
                "raw": info["raw"],
                "per_serving_mg": record["caffeine"],
                "note": info["note"],
            }
        )
    return rows


def _package_rows(state: BuildState) -> list[Record]:
    """包裝含多份的商品：營養素是每份，整包要乘以份數；方便決定名稱要不要註明整包規格。"""
    return [
        {
            "vendor_product_code": code,
            "name": record["name"],
            "per_serving": f"{record['serving_amount']:g}{record['serving_unit']}",
            "total_servings": record["total_servings"],
            "package_total": f"{record['serving_amount'] * record['total_servings']:g}{record['serving_unit']}",
            "calories_per_serving": record["calories"],
            "calories_package": round(record["calories"] * record["total_servings"], 1),
        }
        for code, record in state.records.items()
        if record["total_servings"] > 1
    ]


def _write_outputs(out_dir: Path, state: BuildState) -> None:
    _write_csv(out_dir / "link-candidates.csv", state.match.candidates, _CANDIDATE_COLUMNS)
    _write_csv(
        out_dir / "names-changed.csv",
        _name_changes(state),
        ["vendor_product_code", "name", "original_name"],
    )
    pending_rows = [
        {
            "vendor_product_code": key,
            "name": state.records[key]["name"],
            "reason": state.match.clashes[key],
        }
        for key in state.pending
    ]
    _write_csv(out_dir / "pending.csv", pending_rows, ["vendor_product_code", "name", "reason"])
    _write_csv(out_dir / "caffeine-check.csv", _caffeine_rows(state), _CAFFEINE_COLUMNS)
    _write_csv(out_dir / "packages.csv", _package_rows(state), _PACKAGE_COLUMNS)


def _unfixed_warnings(state: BuildState) -> list[str]:
    """尚未被修正檔處理的「欄位無法確定」項目；已修正的不再列出，避免誤導。"""
    fixed = {match.group(1) for line in state.applied_fixes if (match := re.match(r"- `([^`]+)`", line))}
    return sorted(
        {line for line in state.log.warnings if (m := re.match(r"- `([^`]+)`", line)) and m.group(1) not in fixed}
    )


def _sections(state: BuildState) -> dict[str, list[str]]:
    changed = [
        f"- `{key}` {state.original_names[key]} → **{record['name']}**"
        for key, record in state.records.items()
        if record["name"] != state.original_names[key]
    ]
    clashes = [f"- `{key}` {state.records[key]['name']}：{state.match.clashes[key]}" for key in state.pending]
    candidates = [
        f"- [{c['confidence']}] `{c['vendor_product_code']}` {c['crawl_name']}"
        f" ↔ DB id={c['food_item_id']} {c['db_name']}"
        f"（{c['db_vendor'] or '無廠商'}；熱量 {c['crawl_calories']}／{c['db_calories']}）"
        for c in state.match.candidates
    ]
    return {
        "同 CMNO 多筆合併時有差異（取熱量最高者、過敏原取聯集）": state.differ,
        "來源明顯錯誤、已自動更正": sorted(set(state.log.fixes)),
        "欄位無法確定（已留空，未猜測；可用 rules/fixes.csv 補值）": _unfixed_warnings(state),
        "人工修正（rules/fixes.csv）已套用": state.applied_fixes,
        "已自動加註／改名": changed,
        "同名但無法自動區分（請用 rules/renames.csv）": state.unresolved,
        "待決定：與 DB 衝突（未寫入匯入檔）": clashes,
        "疑似同商品候選（確認後寫入 rules/links.csv 再重跑 make family-build）": candidates,
    }


def _summary(state: BuildState, ready: list[Record], batches: list[Path]) -> list[str]:
    linked = sum(1 for record in ready if record.get("link_to_food_item_id"))
    return [
        f"- 去重後商品：{len(state.records)}",
        f"- 可匯入：{len(ready)}（其中連結既有食物 {linked}）",
        f"- 匯入檔批次：{', '.join(path.name for path in batches) or '無'}",
        f"- 套用的連結：{len(state.links)}",
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=paths.FOODS_FILE, help="爬蟲輸出 JSON")
    parser.add_argument("--output-dir", type=Path, default=paths.OUT_DIR, help="報告等中間檔的資料夾")
    parser.add_argument("--import-dir", type=Path, default=paths.IMPORT_DIR, help="最終匯入檔的資料夾（要進版控）")
    parser.add_argument("--existing", type=Path, help="（選用）DB 匯出的 TSV，用來提前比對名稱衝突；匯入檔本身不需要")
    parser.add_argument("--rename-file", type=Path, default=paths.RENAMES_FILE, help="CSV：vendor_product_code,name")
    parser.add_argument(
        "--link-file",
        type=Path,
        default=paths.LINKS_FILE,
        help="CSV：vendor_product_code,food_item_id（人工確認為同一商品的既有食物，id 以正式區為準）",
    )
    parser.add_argument(
        "--fixes-file", type=Path, default=paths.FIXES_FILE, help="CSV：vendor_product_code,field,value"
    )
    parser.add_argument("--brand-file", type=Path, default=paths.BRANDS_FILE, help="CSV：prefix,brand")
    parser.add_argument("--exclude-file", type=Path, help="每行一個不匯入的 CMNO，# 開頭為註解")
    parser.add_argument("--batch-size", type=int, default=_DEFAULT_BATCH_SIZE)
    build(parser.parse_args())


if __name__ == "__main__":
    main()
