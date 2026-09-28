"""Fitness request schema 專用 Decimal capacity aliases。"""

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

from app.features.fitness.constants import (
    WORKOUT_RPE_MAX,
    WORKOUT_RPE_MAX_DIGITS,
    WORKOUT_RPE_PLACES,
    WORKOUT_WEIGHT_MAX,
    WORKOUT_WEIGHT_MAX_DIGITS,
    WORKOUT_WEIGHT_PLACES,
)
from app.shared.numeric import ApiDecimal, normalize_decimal_places


def _normalize_and_validate(places: int, maximum: Decimal) -> Callable[[Decimal], Decimal]:
    def _validator(value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("訓練數值超出可儲存範圍")
        normalized = normalize_decimal_places(value, places)
        if abs(normalized) > maximum:
            raise ValueError("訓練數值超出可儲存範圍")
        return normalized

    return _validator


WorkoutWeightApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate(WORKOUT_WEIGHT_PLACES, WORKOUT_WEIGHT_MAX)),
    Field(
        ge=0,
        le=WORKOUT_WEIGHT_MAX,
        max_digits=WORKOUT_WEIGHT_MAX_DIGITS,
        decimal_places=WORKOUT_WEIGHT_PLACES,
    ),
]
# 讀取用：保留接受 0，讓收緊前寫入的歷史資料仍可序列化
WorkoutRpeApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate(WORKOUT_RPE_PLACES, WORKOUT_RPE_MAX)),
    Field(
        ge=0,
        le=10,
        max_digits=WORKOUT_RPE_MAX_DIGITS,
        decimal_places=WORKOUT_RPE_PLACES,
    ),
]
# 寫入用：RPE 量表為 1–10，0 不是有效輸入（L-047）
WorkoutRpeInputApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate(WORKOUT_RPE_PLACES, WORKOUT_RPE_MAX)),
    Field(
        ge=1,
        le=10,
        max_digits=WORKOUT_RPE_MAX_DIGITS,
        decimal_places=WORKOUT_RPE_PLACES,
    ),
]
