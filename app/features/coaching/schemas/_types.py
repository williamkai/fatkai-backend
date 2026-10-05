"""Coaching 課表目標專用的 Decimal alias（精度對齊 WorkoutSet，但不 import fitness 的私有模組）。"""

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

from app.features.coaching.constants import (
    TRAINING_RPE_MAX,
    TRAINING_RPE_MAX_DIGITS,
    TRAINING_RPE_MIN,
    TRAINING_RPE_PLACES,
    TRAINING_WEIGHT_MAX,
    TRAINING_WEIGHT_MAX_DIGITS,
    TRAINING_WEIGHT_PLACES,
)
from app.shared.numeric import ApiDecimal, normalize_decimal_places


def _normalize_and_validate(places: int, maximum: Decimal) -> Callable[[Decimal], Decimal]:
    def _validator(value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("目標數值超出可儲存範圍")
        normalized = normalize_decimal_places(value, places)
        if abs(normalized) > maximum:
            raise ValueError("目標數值超出可儲存範圍")
        return normalized

    return _validator


TargetWeightApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate(TRAINING_WEIGHT_PLACES, TRAINING_WEIGHT_MAX)),
    Field(
        ge=0,
        le=TRAINING_WEIGHT_MAX,
        max_digits=TRAINING_WEIGHT_MAX_DIGITS,
        decimal_places=TRAINING_WEIGHT_PLACES,
    ),
]
TargetRpeApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate(TRAINING_RPE_PLACES, Decimal(TRAINING_RPE_MAX))),
    Field(
        ge=TRAINING_RPE_MIN,
        le=TRAINING_RPE_MAX,
        max_digits=TRAINING_RPE_MAX_DIGITS,
        decimal_places=TRAINING_RPE_PLACES,
    ),
]
