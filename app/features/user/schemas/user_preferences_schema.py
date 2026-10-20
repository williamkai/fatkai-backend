from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import Allergen, VendorChannel
from app.shared.numeric import ApiDecimal, normalize_decimal_places

DIET_SEARCH_KEYWORD_MAX_COUNT = 12
DIET_SEARCH_KEYWORD_MAX_LEN = 20

NOTE_TAG_SHORTCUT_MAX_COUNT = 12
NOTE_TAG_SHORTCUT_MAX_LEN = 50

# 食物推薦預設清單上限：Category／Vendor／Channel 對齊推薦端點的篩選清單上限
FOOD_REC_LIST_MAX_COUNT = 10
FOOD_REC_TOLERANCE_PCT_MAX = 100
FOOD_REC_TOLERANCE_G_MAX = 500


def _dedupe[T](values: list[T]) -> list[T]:
    """清單保留首次出現順序並去除重複。"""
    return list(dict.fromkeys(values))


def _round_tolerance(value: Decimal | None) -> Decimal | None:
    # 容許值固定 1 位小數（百分比與公克共用）
    return None if value is None else normalize_decimal_places(value, 1)


_TolerancePct = Annotated[ApiDecimal, Field(ge=0, le=FOOD_REC_TOLERANCE_PCT_MAX), AfterValidator(_round_tolerance)]
_ToleranceGram = Annotated[ApiDecimal, Field(ge=0, le=FOOD_REC_TOLERANCE_G_MAX), AfterValidator(_round_tolerance)]
_FoodRecIds = Annotated[list[int], Field(max_length=FOOD_REC_LIST_MAX_COUNT), AfterValidator(_dedupe)]
_FoodRecChannels = Annotated[list[VendorChannel], Field(max_length=FOOD_REC_LIST_MAX_COUNT), AfterValidator(_dedupe)]
# 過敏原上限由列舉成員數推導，與推薦端點 exclude_allergens 一致
_FoodRecAllergens = Annotated[list[Allergen], Field(max_length=len(Allergen)), AfterValidator(_dedupe)]


def _reject_explicit_nulls(model: BaseModel) -> None:
    """偏好 PATCH 各層都不接受 null：省略代表不變，清空請送空陣列（R-018）。"""
    for field_name in model.model_fields_set:
        if getattr(model, field_name) is None:
            raise ValueError(f"{field_name} 不可設為 null，清空請送空陣列")


def _normalize_search_keywords(keywords: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in keywords:
        keyword = raw.strip()
        if not keyword or keyword in seen:
            continue
        seen.add(keyword)
        result.append(keyword)
    return result


class DietLogPreferences(AutoSchema):
    search_keywords: list[str] = Field(default_factory=list, description="飲食紀錄搜尋捷徑關鍵字")

    @field_validator("search_keywords")
    @classmethod
    def validate_search_keywords(cls, keywords: list[str]) -> list[str]:
        normalized = _normalize_search_keywords(keywords)
        if len(normalized) > DIET_SEARCH_KEYWORD_MAX_COUNT:
            raise ValueError(f"搜尋捷徑最多 {DIET_SEARCH_KEYWORD_MAX_COUNT} 個")
        for keyword in normalized:
            if len(keyword) > DIET_SEARCH_KEYWORD_MAX_LEN:
                raise ValueError(f"搜尋捷徑單一關鍵字不可超過 {DIET_SEARCH_KEYWORD_MAX_LEN} 字")
        return normalized


class DietLogPreferencesPatch(AutoSchema):
    # 未知 key 一律 422，避免拼錯的欄位被默默忽略（R-019）
    model_config = ConfigDict(extra="forbid")

    search_keywords: list[str] | None = Field(
        None, description="飲食紀錄搜尋捷徑關鍵字（整包替換）", json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> Self:
        _reject_explicit_nulls(self)
        return self

    @field_validator("search_keywords")
    @classmethod
    def validate_search_keywords(cls, keywords: list[str] | None) -> list[str] | None:
        if keywords is None:
            return None
        normalized = _normalize_search_keywords(keywords)
        if len(normalized) > DIET_SEARCH_KEYWORD_MAX_COUNT:
            raise ValueError(f"搜尋捷徑最多 {DIET_SEARCH_KEYWORD_MAX_COUNT} 個")
        for keyword in normalized:
            if len(keyword) > DIET_SEARCH_KEYWORD_MAX_LEN:
                raise ValueError(f"搜尋捷徑單一關鍵字不可超過 {DIET_SEARCH_KEYWORD_MAX_LEN} 字")
        return normalized


class NotePreferences(AutoSchema):
    tag_shortcuts: list[str] = Field(default_factory=list, description="筆記標籤快篩清單")

    @field_validator("tag_shortcuts")
    @classmethod
    def validate_tag_shortcuts(cls, tags: list[str]) -> list[str]:
        normalized = _normalize_search_keywords(tags)
        if len(normalized) > NOTE_TAG_SHORTCUT_MAX_COUNT:
            raise ValueError(f"標籤快篩最多 {NOTE_TAG_SHORTCUT_MAX_COUNT} 個")
        for tag in normalized:
            if len(tag) > NOTE_TAG_SHORTCUT_MAX_LEN:
                raise ValueError(f"標籤快篩單一標籤不可超過 {NOTE_TAG_SHORTCUT_MAX_LEN} 字")
        return normalized


class NotePreferencesPatch(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    tag_shortcuts: list[str] | None = Field(
        None, description="筆記標籤快篩清單（整包替換）", json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> Self:
        _reject_explicit_nulls(self)
        return self

    @field_validator("tag_shortcuts")
    @classmethod
    def validate_tag_shortcuts(cls, tags: list[str] | None) -> list[str] | None:
        if tags is None:
            return None
        normalized = _normalize_search_keywords(tags)
        if len(normalized) > NOTE_TAG_SHORTCUT_MAX_COUNT:
            raise ValueError(f"標籤快篩最多 {NOTE_TAG_SHORTCUT_MAX_COUNT} 個")
        for tag in normalized:
            if len(tag) > NOTE_TAG_SHORTCUT_MAX_LEN:
                raise ValueError(f"標籤快篩單一標籤不可超過 {NOTE_TAG_SHORTCUT_MAX_LEN} 字")
        return normalized


class NutrientRangeMode(StrEnum):
    """食物推薦營養素範圍模式（與前端 Range Mode 對應）"""

    TARGET = "target"
    MAX_ONLY = "max_only"
    UNLIMITED = "unlimited"


def _validate_tolerances(mode: NutrientRangeMode, lower: Decimal | None, upper: Decimal | None) -> None:
    if mode == NutrientRangeMode.TARGET and (lower is None or upper is None):
        raise ValueError("target 模式必須同時提供下限與上限容許值")
    if mode == NutrientRangeMode.MAX_ONLY and lower is not None:
        raise ValueError("max_only 模式不可提供下限容許值")
    if mode == NutrientRangeMode.UNLIMITED and (lower is not None or upper is not None):
        raise ValueError("unlimited 模式不可提供容許值")


class CaloriesRangePreference(AutoSchema):
    """熱量預設容許值（單位：百分比 %，相對於前端算出的剩餘量；非每日絕對值）"""

    model_config = ConfigDict(extra="forbid")

    mode: NutrientRangeMode = Field(
        ..., description="target＝達標（下限與上限）；max_only＝只設上限；unlimited＝不限制"
    )
    lower_tolerance_pct: _TolerancePct | None = Field(
        None, description="target 專用：可低於剩餘量的百分比（%，0～100，1 位小數）；min＝剩餘量×(1−值/100)"
    )
    upper_tolerance_pct: _TolerancePct | None = Field(
        None, description="target／max_only 用：可高於剩餘量的百分比（%，0～100，1 位小數）；max＝剩餘量×(1+值/100)"
    )

    @model_validator(mode="after")
    def validate_mode_tolerances(self) -> Self:
        _validate_tolerances(self.mode, self.lower_tolerance_pct, self.upper_tolerance_pct)
        return self


class MacroRangePreference(AutoSchema):
    """蛋白質／脂肪／碳水預設容許值（單位：公克 g，與剩餘量相加減；非每日絕對值）"""

    model_config = ConfigDict(extra="forbid")

    mode: NutrientRangeMode = Field(
        ..., description="target＝達標（下限與上限）；max_only＝只設上限；unlimited＝不限制"
    )
    lower_tolerance_g: _ToleranceGram | None = Field(
        None, description="target 專用：可低於剩餘量的公克數（g，0～500，1 位小數）；min＝剩餘量−值"
    )
    upper_tolerance_g: _ToleranceGram | None = Field(
        None, description="target／max_only 用：可高於剩餘量的公克數（g，0～500，1 位小數）；max＝剩餘量＋值"
    )

    @model_validator(mode="after")
    def validate_mode_tolerances(self) -> Self:
        _validate_tolerances(self.mode, self.lower_tolerance_g, self.upper_tolerance_g)
        return self


class FoodRecommendationPreferences(AutoSchema):
    calories: CaloriesRangePreference | None = Field(None, description="熱量容許值（百分比 %）")
    protein: MacroRangePreference | None = Field(None, description="蛋白質容許值（公克 g）")
    fat: MacroRangePreference | None = Field(None, description="脂肪容許值（公克 g）")
    carbohydrates: MacroRangePreference | None = Field(None, description="碳水容許值（公克 g）")
    exclude_allergens: _FoodRecAllergens = Field(default_factory=list, description="預設排除的過敏原代碼")
    exclude_category_ids: _FoodRecIds = Field(default_factory=list, description="預設排除的 Food Category id")
    vendor_ids: _FoodRecIds = Field(default_factory=list, description="預設包含的 Vendor id")
    channels: _FoodRecChannels = Field(default_factory=list, description="預設包含的 Vendor Channel 代碼")


class FoodRecommendationPreferencesPatch(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    calories: CaloriesRangePreference | None = Field(
        None,
        description="熱量容許值（百分比 %；整組替換，不與既有設定逐欄合併）",
        json_schema_extra=omit_null_in_json_schema,
    )
    protein: MacroRangePreference | None = Field(
        None,
        description="蛋白質容許值（公克 g；整組替換）",
        json_schema_extra=omit_null_in_json_schema,
    )
    fat: MacroRangePreference | None = Field(
        None, description="脂肪容許值（公克 g；整組替換）", json_schema_extra=omit_null_in_json_schema
    )
    carbohydrates: MacroRangePreference | None = Field(
        None, description="碳水容許值（公克 g；整組替換）", json_schema_extra=omit_null_in_json_schema
    )
    exclude_allergens: _FoodRecAllergens | None = Field(
        None,
        description=f"預設排除的過敏原代碼（整包替換，最多 {len(Allergen)} 個）",
        json_schema_extra=omit_null_in_json_schema,
    )
    exclude_category_ids: _FoodRecIds | None = Field(
        None,
        description=f"預設排除的 Food Category id（整包替換，最多 {FOOD_REC_LIST_MAX_COUNT} 個）",
        json_schema_extra=omit_null_in_json_schema,
    )
    vendor_ids: _FoodRecIds | None = Field(
        None,
        description=f"預設包含的 Vendor id（整包替換，最多 {FOOD_REC_LIST_MAX_COUNT} 個）",
        json_schema_extra=omit_null_in_json_schema,
    )
    channels: _FoodRecChannels | None = Field(
        None,
        description=f"預設包含的 Vendor Channel 代碼（整包替換，最多 {FOOD_REC_LIST_MAX_COUNT} 個）",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> Self:
        _reject_explicit_nulls(self)
        return self


class UserPreferences(AutoSchema):
    version: int = Field(1, description="偏好設定結構版本")
    diet_log: DietLogPreferences | None = Field(None, description="飲食紀錄模組偏好")
    note: NotePreferences | None = Field(None, description="筆記模組偏好")
    food_recommendation: FoodRecommendationPreferences | None = Field(None, description="食物推薦預設值")


def default_user_preferences() -> UserPreferences:
    return UserPreferences(version=1, diet_log=None, note=None, food_recommendation=None)


UserPreferencesField = Annotated[
    UserPreferences,
    Field(default_factory=default_user_preferences, description="UI 偏好設定"),
]


class UserPreferencesPatch(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    diet_log: DietLogPreferencesPatch | None = Field(
        None, description="飲食紀錄模組偏好（partial）", json_schema_extra=omit_null_in_json_schema
    )
    note: NotePreferencesPatch | None = Field(
        None, description="筆記模組偏好（partial）", json_schema_extra=omit_null_in_json_schema
    )
    food_recommendation: FoodRecommendationPreferencesPatch | None = Field(
        None, description="食物推薦預設值（partial）", json_schema_extra=omit_null_in_json_schema
    )

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> Self:
        _reject_explicit_nulls(self)
        return self
