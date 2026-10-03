import pytest
from pydantic import TypeAdapter

from app.features.health.schemas.body_metric_schema import BodyMetricRead


@pytest.mark.unit
def test_response_json_schema_given_defaulted_nullable_fields_will_mark_them_required() -> None:
    """回應 schema 的預設值欄位必須是 required，前端 openapi-typescript 才會產生非可省略的型別。"""
    schema = TypeAdapter(BodyMetricRead).json_schema(mode="serialization")

    assert {"height", "body_fat", "activity_level", "bmr", "tdee", "calorie_offset"} <= set(schema["required"])


@pytest.mark.unit
def test_request_json_schema_given_defaulted_fields_will_stay_optional() -> None:
    from app.features.health.schemas.body_metric_schema import BodyMetricCreate

    schema = TypeAdapter(BodyMetricCreate).json_schema(mode="validation")

    assert "height" not in schema.get("required", [])
