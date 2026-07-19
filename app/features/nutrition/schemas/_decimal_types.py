"""nutrition request schema 專用 Decimal Annotated（精度契約；JSON 沿用 ApiDecimal）。"""

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field

from app.features.nutrition.constants import (
    CALORIES_MAX,
    CALORIES_MAX_DIGITS,
    MACRO_MAX,
    MACRO_MAX_DIGITS,
    SERVING_MAX,
    SERVING_MAX_DIGITS,
    SODIUM_MAX,
    SODIUM_MAX_DIGITS,
)
from app.features.nutrition.utils import nutrition_numeric_fits
from app.shared.numeric import (
    PLACES_CALORIES,
    PLACES_MACROS,
    PLACES_SERVING,
    PLACES_SODIUM,
    ApiDecimal,
    normalize_decimal_places,
)

# --- 私有輔助 ---


def _sanitize_required_nutrient(value: object) -> object:
    """Food 必填營養欄位：null / 空字串 → 0（before coercion）。"""
    if value is None or value == "":
        return Decimal("0")
    return value


def _after_normalize_and_validate(places: int, maximum: Decimal) -> Callable[[Decimal], Decimal]:
    """產生 AfterValidator：先依欄位 scale round，再檢查 Numeric capacity。"""

    def _validator(value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("數值超出可儲存範圍")
        normalized = normalize_decimal_places(value, places)
        if not nutrition_numeric_fits(normalized, maximum):
            raise ValueError("數值超出可儲存範圍")
        return normalized

    return _validator


# --- 公開 Annotated（request）---

ServingApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_after_normalize_and_validate(PLACES_SERVING, SERVING_MAX)),
    Field(
        ge=-SERVING_MAX,
        le=SERVING_MAX,
        max_digits=SERVING_MAX_DIGITS,
        decimal_places=PLACES_SERVING,
    ),
]
CaloriesApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_after_normalize_and_validate(PLACES_CALORIES, CALORIES_MAX)),
    Field(
        ge=-CALORIES_MAX,
        le=CALORIES_MAX,
        max_digits=CALORIES_MAX_DIGITS,
        decimal_places=PLACES_CALORIES,
    ),
]
MacroApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_after_normalize_and_validate(PLACES_MACROS, MACRO_MAX)),
    Field(
        ge=-MACRO_MAX,
        le=MACRO_MAX,
        max_digits=MACRO_MAX_DIGITS,
        decimal_places=PLACES_MACROS,
    ),
]
SodiumApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_after_normalize_and_validate(PLACES_SODIUM, SODIUM_MAX)),
    Field(
        ge=-SODIUM_MAX,
        le=SODIUM_MAX,
        max_digits=SODIUM_MAX_DIGITS,
        decimal_places=PLACES_SODIUM,
    ),
]

RequiredCaloriesApiDecimal = Annotated[
    ApiDecimal,
    BeforeValidator(_sanitize_required_nutrient),
    AfterValidator(_after_normalize_and_validate(PLACES_CALORIES, CALORIES_MAX)),
    Field(
        ge=-CALORIES_MAX,
        le=CALORIES_MAX,
        max_digits=CALORIES_MAX_DIGITS,
        decimal_places=PLACES_CALORIES,
    ),
]
RequiredMacroApiDecimal = Annotated[
    ApiDecimal,
    BeforeValidator(_sanitize_required_nutrient),
    AfterValidator(_after_normalize_and_validate(PLACES_MACROS, MACRO_MAX)),
    Field(
        ge=-MACRO_MAX,
        le=MACRO_MAX,
        max_digits=MACRO_MAX_DIGITS,
        decimal_places=PLACES_MACROS,
    ),
]
