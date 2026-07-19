"""Health request schema 專用 Decimal capacity alias。"""

from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

from app.features.health.constants import BODY_METRIC_MAX, BODY_METRIC_MAX_DIGITS, BODY_METRIC_PLACES
from app.features.health.utils.numeric import health_numeric_fits
from app.shared.numeric import ApiDecimal, normalize_decimal_places


def _normalize_and_validate_body_metric(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("身體數據超出可儲存範圍")
    normalized = normalize_decimal_places(value, BODY_METRIC_PLACES)
    if not health_numeric_fits(normalized, BODY_METRIC_MAX):
        raise ValueError("身體數據超出可儲存範圍")
    return normalized


BodyMetricApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate_body_metric),
    Field(
        ge=-BODY_METRIC_MAX,
        le=BODY_METRIC_MAX,
        max_digits=BODY_METRIC_MAX_DIGITS,
        decimal_places=BODY_METRIC_PLACES,
    ),
]
