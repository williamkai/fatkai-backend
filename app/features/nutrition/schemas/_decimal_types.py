"""nutrition request schema 專用 Decimal Annotated（精度契約；JSON 沿用 ApiDecimal）。"""

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator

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


def _after_normalize_optional(places: int) -> Callable[[Decimal | None], Decimal | None]:
    """產生 AfterValidator：None 保留，其餘 round 至 places。"""

    def _validator(value: Decimal | None) -> Decimal | None:
        if value is None:
            return value
        return normalize_decimal_places(value, places)

    return _validator


# --- 公開 Annotated（request）---

ServingApiDecimal = Annotated[ApiDecimal, AfterValidator(_after_normalize_optional(PLACES_SERVING))]
CaloriesApiDecimal = Annotated[ApiDecimal, AfterValidator(_after_normalize_optional(PLACES_CALORIES))]
MacroApiDecimal = Annotated[ApiDecimal, AfterValidator(_after_normalize_optional(PLACES_MACROS))]
SodiumApiDecimal = Annotated[ApiDecimal, AfterValidator(_after_normalize_optional(PLACES_SODIUM))]

RequiredCaloriesApiDecimal = Annotated[
    ApiDecimal,
    BeforeValidator(_sanitize_required_nutrient),
    AfterValidator(_after_normalize_optional(PLACES_CALORIES)),
]
RequiredMacroApiDecimal = Annotated[
    ApiDecimal,
    BeforeValidator(_sanitize_required_nutrient),
    AfterValidator(_after_normalize_optional(PLACES_MACROS)),
]
