"""全家匯入轉換腳本：解析、改名、與 DB 比對與人工決策檔。"""

from typing import Any

import pytest

from scripts.family_mart.build import (
    DbFood,
    FamilyImportBuildError,
    NormalizeLog,
    apply_brands,
    apply_fixes,
    dedupe_by_key,
    map_allergens,
    match_existing,
    normalize_product,
    parse_caffeine,
    parse_note,
    qualify_names,
    short_manufacturer,
)

pytestmark = pytest.mark.unit


def _raw(
    cmno: str = "0558422", name: str = "鹽蔥燒肉飯糰", maker: str | None = "屏榮食品股份有限公司", **extra: Any
) -> dict:
    nutrients = {
        "PROTEIN": 5.7,
        "TOTALFAT": 3.2,
        "SATFAT": 0.6,
        "TRANSFAT": 0,
        "CARBOHYDRATE": 30.8,
        "SODIUM": 349,
        "SUGAR": 0,
        "CAFFEINE": None,
    }
    return {
        "CMNO": cmno,
        "PRODNAME": name,
        "VEND_DESC": maker,
        "CATEGORY_NAME": "壽司手卷飯糰",
        "NOTE": "每份熱量174大卡;每份規格105公克;(本包裝含1份);",
        "PROD_PIC": "003004.0558422.jpg",
        "NUTRIENTS": [nutrients],
        "ANAPHY": [],
    } | extra


def _records(*raws: dict) -> dict:
    kept, _ = dedupe_by_key(list(raws), NormalizeLog())
    return kept


def _db(food_id: int, name: str = "鹽蔥燒肉飯糰", **overrides: Any) -> DbFood:
    fields: dict[str, Any] = {
        "id": food_id,
        "name": name,
        "brand": "",
        "calories": 174.0,
        "serving_amount": 105.0,
        "serving_unit": "公克",
        "manufacturer": "",
        "vendor_code": "",
        "vendor_product_code": "",
    }
    return DbFood(**(fields | overrides))


def test_parse_note_given_missing_serving_will_default_to_one_serving() -> None:
    assert parse_note("每份熱量110大卡", "1") == (110.0, 1.0, "份", 1.0)


def test_parse_note_given_no_calories_will_raise() -> None:
    with pytest.raises(FamilyImportBuildError):
        parse_note("沒有熱量", "1")


@pytest.mark.parametrize(
    ("raw", "amount", "unit", "expected"),
    [
        (None, 100, "毫升", (None, None)),
        (12, 100, "毫升", (12.0, None)),
        ("45mg", 100, "毫升", (45.0, None)),
        ("52毫克", 100, "毫升", (52.0, None)),
        ("20mg/100mL以下", 350, "毫升", (70.0, None)),
        ("每100毫升含30毫克", 200, "毫升", (60.0, None)),
        ("30mg/杯", 360, "毫升", (30.0, None)),
        ("無", 100, "毫升", (0.0, None)),
        ("-", 100, "毫升", (None, None)),
        ("~", 100, "公克", (None, None)),
    ],
)
def test_parse_caffeine_given_known_formats_will_convert_to_mg_per_serving(
    raw: object, amount: float, unit: str, expected: tuple[float | None, str | None]
) -> None:
    assert parse_caffeine(raw, amount, unit) == expected


def test_parse_caffeine_given_per_volume_but_gram_serving_will_leave_empty_with_reason() -> None:
    value, problem = parse_caffeine("20mg/100mL以下", 120, "公克")

    assert value is None
    assert problem is not None
    assert "無法換算" in problem


def test_parse_caffeine_given_garbled_text_will_not_guess() -> None:
    value, problem = parse_caffeine("24ml/100mg", 100, "毫升")

    assert (value, problem is not None) == (None, True)


def test_map_allergens_given_labels_will_map_sulfite_prefix_and_dedupe() -> None:
    labels = [
        "牛奶、羊奶及其製品",
        "使用亞硫酸鹽類等，其終產品以二氧化硫殘留量計每公斤十毫克以上之製品",
        "牛奶、羊奶及其製品",
    ]

    assert map_allergens(labels, "1") == ["milk", "sulfite"]


def test_map_allergens_given_unknown_label_will_stop_instead_of_dropping_it() -> None:
    with pytest.raises(FamilyImportBuildError, match="未知的過敏原"):
        map_allergens(["火星食物"], "1")


def test_normalize_product_given_picture_and_allergens_will_build_url_and_codes() -> None:
    record = normalize_product(_raw(ANAPHY=["蛋類及其製品"]), NormalizeLog())

    assert record["external_image_url"] == "https://foodsafety.family.com.tw/product_img/003004.0558422.jpg"
    assert (record["allergens"], record["category_code"], record["manufacturer"]) == (
        ["egg"],
        "rice_roll",
        "屏榮食品股份有限公司",
    )


def test_dedupe_by_key_given_same_cmno_from_two_companies_will_merge_into_one_record() -> None:
    kept, differ = dedupe_by_key(
        [_raw(maker="屏榮食品股份有限公司"), _raw(maker="晉欣食品股份有限公司")], NormalizeLog()
    )

    assert list(kept) == ["0558422"]
    assert differ == []


def test_dedupe_by_key_given_different_values_will_take_highest_calories_whole_record() -> None:
    low = _raw(maker="晉欣食品股份有限公司", NOTE="每份熱量174大卡;每份規格105公克;(本包裝含1份);")
    high = _raw(maker="屏榮食品股份有限公司", NOTE="每份熱量179大卡;每份規格107公克;(本包裝含1份);")

    kept, differ = dedupe_by_key([low, high], NormalizeLog())

    chosen = kept["0558422"]
    assert (chosen["calories"], chosen["serving_amount"], chosen["manufacturer"]) == (
        179.0,
        107.0,
        "屏榮食品股份有限公司",
    )
    assert len(differ) == 1
    assert "174 / 179 → 取 179" in differ[0]


def test_dedupe_by_key_given_different_allergens_will_take_union_not_the_chosen_records_only() -> None:
    fewer = _raw(maker="甲", NOTE="每份熱量200大卡;", ANAPHY=["蛋類及其製品"])
    more = _raw(maker="乙", NOTE="每份熱量100大卡;", ANAPHY=["大豆及其製品", "蛋類及其製品"])

    kept, _ = dedupe_by_key([fewer, more], NormalizeLog())

    assert kept["0558422"]["calories"] == 200.0
    assert sorted(kept["0558422"]["allergens"]) == ["egg", "soy"]


def test_dedupe_by_key_given_single_record_will_not_report_anything() -> None:
    kept, differ = dedupe_by_key([_raw(), _raw(cmno="1", name="別的")], NormalizeLog())

    assert len(kept) == 2
    assert differ == []


@pytest.mark.parametrize(
    ("company", "expected"),
    [
        ("屏榮食品股份有限公司", "屏榮"),
        ("晉欣食品股份有限公司", "晉欣"),
        ("新豐鮮食廠", "新豐鮮食廠"),
        ("食品股份有限公司", "食品"),
        (None, ""),
    ],
)
def test_short_manufacturer_given_company_name_will_strip_corporate_suffix(company: str | None, expected: str) -> None:
    assert short_manufacturer(company) == expected


def test_qualify_names_given_same_name_different_serving_will_suffix_serving_first() -> None:
    small = _raw(cmno="1", name="韓式泡菜", maker="甲公司", NOTE="每份熱量16大卡;每份規格38公克;")
    large = _raw(cmno="2", name="韓式泡菜", maker="乙公司", NOTE="每份熱量26大卡;每份規格64公克;")
    records = _records(small, large)

    qualified, unresolved = qualify_names(records, set())

    assert unresolved == []
    assert len(qualified) == 2
    assert sorted(r["name"] for r in records.values()) == ["韓式泡菜（38公克）", "韓式泡菜（64公克）"]


def test_qualify_names_given_same_serving_will_fall_back_to_manufacturer() -> None:
    first = _raw(cmno="1", name="王子麵", maker="甲甲食品股份有限公司", NOTE="每份熱量200大卡;每份規格40公克;")
    second = _raw(cmno="2", name="王子麵", maker="乙乙食品股份有限公司", NOTE="每份熱量210大卡;每份規格40公克;")
    records = _records(first, second)

    _, unresolved = qualify_names(records, set())

    assert unresolved == []
    assert sorted(r["name"] for r in records.values()) == ["王子麵（乙乙）", "王子麵（甲甲）"]


def test_qualify_names_given_everything_equal_except_code_will_fall_back_to_code() -> None:
    first = _raw(cmno="111", name="同款", maker="同一家")
    second = _raw(cmno="222", name="同款", maker="同一家")
    records = _records(first, second)

    qualify_names(records, set())

    assert sorted(r["name"] for r in records.values()) == ["同款（111）", "同款（222）"]


def test_qualify_names_given_explicit_rename_will_not_touch_that_record() -> None:
    first = _raw(cmno="1", name="韓式泡菜", NOTE="每份熱量16大卡;每份規格38公克;")
    second = _raw(cmno="2", name="韓式泡菜", NOTE="每份熱量26大卡;每份規格64公克;")
    records = _records(first, second)
    records["1"]["name"] = "人工指定名稱"

    qualify_names(records, {"1"})

    assert records["1"]["name"] == "人工指定名稱"


def test_match_existing_given_same_name_and_nutrition_will_be_high_candidate_and_pending() -> None:
    records = _records(_raw())

    result = match_existing(records, [_db(5)])

    assert [(c["confidence"], c["food_item_id"]) for c in result.candidates] == [("high", 5)]
    assert list(result.clashes) == list(records)


def test_match_existing_given_same_name_different_nutrition_will_clash_but_still_offer_name_candidate() -> None:
    result = match_existing(_records(_raw()), [_db(5, calories=999.0)])

    assert [(c["confidence"], c["food_item_id"]) for c in result.candidates] == [("name", 5)]
    assert len(result.clashes) == 1


@pytest.mark.parametrize("db_manufacturer", ["屏榮食品股份有限公司", "完全不同的公司", ""])
def test_match_existing_given_db_already_holds_the_code_will_need_no_link_whatever_the_manufacturer(
    db_manufacturer: str,
) -> None:
    owned = _db(5, vendor_code="family_mart", vendor_product_code="0558422", manufacturer=db_manufacturer)

    result = match_existing(_records(_raw()), [owned])

    assert (result.clashes, result.candidates) == ({}, [])


def test_match_existing_given_db_food_holding_other_family_code_will_clash() -> None:
    other = _db(5, vendor_code="family_mart", vendor_product_code="9999999")

    result = match_existing(_records(_raw()), [other])

    assert len(result.clashes) == 1
    assert result.candidates == []


def test_match_existing_given_similar_name_and_equal_calories_will_suggest_possible_candidate() -> None:
    result = match_existing(_records(_raw(name="鹽蔥燒肉飯糰（屏榮）")), [_db(5, name="鹽蔥燒肉飯糰")])

    assert [(c["confidence"], c["food_item_id"]) for c in result.candidates] == [("possible", 5)]
    assert result.clashes == {}


def test_normalize_product_given_beverage_with_milligram_serving_unit_will_correct_to_milliliter() -> None:
    log = NormalizeLog()
    raw = _raw(
        cmno="1528270",
        name="紅茶牛乳",
        CATEGORY_NAME="一般飲料",
        NOTE="每份熱量195.2大卡;每份規格375毫克;(本包裝含1份);",
    )
    raw["NUTRIENTS"][0]["CAFFEINE"] = "20mg/100mL以下"

    record = normalize_product(raw, log)

    assert (record["serving_unit"], record["caffeine"]) == ("毫升", 75.0)
    assert any("應為「毫升」" in line for line in log.fixes)


def test_normalize_product_given_non_beverage_with_milligram_unit_will_not_guess() -> None:
    raw = _raw(name="胺基酸", CATEGORY_NAME="營養食品", NOTE="每份熱量10大卡;每份規格796毫克;")

    record = normalize_product(raw, NormalizeLog())

    assert record["serving_unit"] == "毫克"


def test_normalize_product_given_jelly_drink_in_grams_will_convert_caffeine_assuming_one_gram_per_ml() -> None:
    log = NormalizeLog()
    raw = _raw(
        cmno="1116029",
        name="茶凍",
        CATEGORY_NAME="一般飲料",
        NOTE="每份熱量120大卡;每份規格375公克;(本包裝含1份);",
    )
    raw["NUTRIENTS"][0]["CAFFEINE"] = "20mg/100mL以下"

    record = normalize_product(raw, log)

    assert (record["serving_unit"], record["caffeine"]) == ("公克", 75.0)
    assert "視為毫升" in log.caffeine_rows["1116029"]["note"]


def test_parse_caffeine_given_implausible_concentration_will_refuse_instead_of_guessing() -> None:
    value, problem = parse_caffeine("200mg/100ml以下", 400, "毫升")

    assert value is None
    assert problem is not None
    assert "數值異常" in problem


def test_apply_fixes_given_valid_rows_will_override_fields_and_report_them() -> None:
    records = _records(_raw(cmno="1", name="茶"))

    lines = apply_fixes(records, [("1", "caffeine", "80"), ("1", "serving_unit", "毫升"), ("9", "caffeine", "1")])

    assert (records["1"]["caffeine"], records["1"]["serving_unit"]) == (80.0, "毫升")
    assert len(lines) == 3
    assert "找不到這個商品" in lines[2]


def test_apply_fixes_given_empty_value_will_clear_optional_field() -> None:
    records = _records(_raw(cmno="1", name="茶"))
    records["1"]["caffeine"] = 50.0

    apply_fixes(records, [("1", "caffeine", "")])

    assert records["1"]["caffeine"] is None


@pytest.mark.parametrize(
    ("field_name", "value"),
    [("name", "改名"), ("calories", ""), ("category_code", "nope"), ("calories", "abc")],
)
def test_apply_fixes_given_unsupported_or_invalid_change_will_stop(field_name: str, value: str) -> None:
    records = _records(_raw(cmno="1", name="茶"))

    with pytest.raises((FamilyImportBuildError, ValueError)):
        apply_fixes(records, [("1", field_name, value)])


def test_unfixed_warnings_given_fixed_code_will_hide_it_from_report() -> None:
    from scripts.family_mart.build import BuildState, MatchResult, _unfixed_warnings

    log = NormalizeLog(warnings=["- `1` 甲：咖啡因無法解析", "- `2` 乙：咖啡因無法解析"])
    state = BuildState({}, {}, MatchResult(), set(), [], [], {}, log, ["- `1` 甲：caffeine None → 66.0"])

    assert _unfixed_warnings(state) == ["- `2` 乙：咖啡因無法解析"]


def test_apply_brands_given_prefix_will_set_brand_and_strip_the_first_listed_prefix() -> None:
    records = [{"vendor_product_code": "1", "name": "統一麥香紅茶"}, {"vendor_product_code": "2", "name": "統一布丁"}]

    apply_brands(records, [("統一麥香", "麥香"), ("統一", "統一")])

    assert [(r["brand"], r["name"]) for r in records] == [("麥香", "紅茶"), ("統一", "布丁")]


def test_apply_brands_given_name_too_short_after_strip_will_leave_it_and_report() -> None:
    records = [{"vendor_product_code": "1", "name": "養樂多"}]

    notes = apply_brands(records, [("養樂多", "養樂多")])

    assert "brand" not in records[0]
    assert records[0]["name"] == "養樂多"
    assert len(notes) == 1


def test_apply_brands_given_clash_after_strip_will_stop() -> None:
    records = [{"vendor_product_code": "1", "name": "義美豆漿"}, {"vendor_product_code": "2", "name": "義美　豆漿"}]

    with pytest.raises(FamilyImportBuildError, match="撞名"):
        apply_brands(records, [("義美", "義美")])
