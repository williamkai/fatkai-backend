from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.shared.base_schema import AutoSchema, omit_null_in_json_schema

DIET_SEARCH_KEYWORD_MAX_COUNT = 12
DIET_SEARCH_KEYWORD_MAX_LEN = 20

NOTE_TAG_SHORTCUT_MAX_COUNT = 12
NOTE_TAG_SHORTCUT_MAX_LEN = 50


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


class UserPreferences(AutoSchema):
    version: int = Field(1, description="偏好設定結構版本")
    diet_log: DietLogPreferences | None = Field(None, description="飲食紀錄模組偏好")
    note: NotePreferences | None = Field(None, description="筆記模組偏好")


def default_user_preferences() -> UserPreferences:
    return UserPreferences(version=1, diet_log=None, note=None)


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

    @model_validator(mode="after")
    def reject_explicit_nulls(self) -> Self:
        _reject_explicit_nulls(self)
        return self
