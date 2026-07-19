from datetime import date

import pytest
from pydantic import ValidationError

from app.features.fitness.schemas.workout_schema import (
    WorkoutAggregationParams,
    WorkoutFilterMetadataParams,
    WorkoutSearchParams,
)
from app.features.health.schemas.body_metric_schema import BodyMetricSearchParams
from app.features.nutrition.schemas.diet_log_schema import DietLogSearchParams, DietLogSummaryParams
from app.shared.base_schema import AutoSchema

_RANGE_SCHEMAS: tuple[type[AutoSchema], ...] = (
    DietLogSearchParams,
    DietLogSummaryParams,
    BodyMetricSearchParams,
    WorkoutSearchParams,
    WorkoutFilterMetadataParams,
    WorkoutAggregationParams,
)


@pytest.mark.unit
@pytest.mark.parametrize("schema", _RANGE_SCHEMAS)
@pytest.mark.parametrize(
    ("start_date", "end_date"),
    ((date(2026, 7, 19), date(2026, 7, 19)), (date(2026, 7, 18), date(2026, 7, 19))),
)
def test_date_range_given_equal_or_forward_will_validate(
    schema: type[AutoSchema],
    start_date: date,
    end_date: date,
) -> None:
    result = schema.model_validate({"start_date": start_date, "end_date": end_date})

    values = result.model_dump()
    assert values["start_date"] == start_date
    assert values["end_date"] == end_date


@pytest.mark.unit
@pytest.mark.parametrize("schema", _RANGE_SCHEMAS)
def test_date_range_given_reversed_dates_will_reject_before_query(schema: type[AutoSchema]) -> None:
    with pytest.raises(ValidationError, match="end_date 不可早於 start_date"):
        schema.model_validate({"start_date": "2026-07-19", "end_date": "2026-07-18"})
