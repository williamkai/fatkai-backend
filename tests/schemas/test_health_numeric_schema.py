from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from app.features.health.schemas.body_metric_schema import BodyMetricCreate, BodyMetricUpdate


@pytest.mark.unit
def test_body_metric_schema_given_roundable_exact_capacity_will_normalize_and_accept() -> None:
    parsed = BodyMetricCreate.model_validate(
        {
            "weight": "9999.994",
            "height": "175.555",
            "body_fat": "15.555",
        }
    )

    assert parsed.weight == Decimal("9999.99")
    assert parsed.height == Decimal("175.56")
    assert parsed.body_fat == Decimal("15.56")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (BodyMetricCreate, {"weight": "9999.995"}),
        (BodyMetricCreate, {"weight": "10000"}),
        (BodyMetricUpdate, {"height": "10000"}),
    ],
)
def test_body_metric_schema_given_value_beyond_numeric_capacity_will_reject(
    schema: type[BaseModel],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="身體數據超出可儲存範圍"):
        schema.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_body_metric_schema_given_non_finite_value_will_reject(value: str) -> None:
    with pytest.raises(ValidationError):
        BodyMetricUpdate.model_validate({"weight": value})
