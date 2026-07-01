"""ApiDecimal：OpenAPI schema 與 JSON 序列化契約。"""

from datetime import date
from decimal import Decimal

import pytest

from app.shared.base_schema import AutoSchema
from app.shared.constants import BodyGoalType
from app.shared.numeric import ApiDecimal
from app.use_cases.insights.schemas import InsightsMeta


class _SampleSchema(AutoSchema):
    value: ApiDecimal | None = None


@pytest.mark.unit
def test_api_decimal_given_serialization_schema_will_expose_number_type() -> None:
    """OpenAPI serialization schema 應為 number，而非 decimal 字串 pattern。"""
    prop = _SampleSchema.model_json_schema(mode="serialization")["properties"]["value"]
    types = {item["type"] for item in prop["anyOf"] if "type" in item}
    assert "number" in types
    assert "string" not in types


@pytest.mark.unit
def test_api_decimal_given_model_dump_json_will_emit_float() -> None:
    """JSON 模式序列化應輸出 float number。"""
    model = _SampleSchema(value=Decimal("1800.50"))
    dumped = model.model_dump(mode="json")
    assert dumped["value"] == 1800.5
    assert isinstance(dumped["value"], float)


@pytest.mark.unit
def test_insights_meta_given_avg_consumed_kcal_will_use_number_in_openapi() -> None:
    """綜合分析 meta.avg_consumed_kcal 文件應顯示 number 型別。"""
    prop = InsightsMeta.model_json_schema(mode="serialization")["properties"]["avg_consumed_kcal"]
    types = {item["type"] for item in prop["anyOf"] if "type" in item}
    assert "number" in types
    assert "string" not in types

    meta = InsightsMeta(
        query_start_date=date(2026, 1, 1),
        query_end_date=date(2026, 1, 31),
        effective_start_date=date(2026, 1, 1),
        effective_end_date=date(2026, 1, 31),
        effective_calendar_days=31,
        diet_recorded_days=10,
        diet_imputed_days=5,
        diet_coverage_ratio=0.32,
        body_record_count=2,
        last_body_record_date=date(2026, 1, 15),
        days_after_last_body=0,
        avg_consumed_kcal=Decimal("1800.50"),
        can_compute_energy=True,
        can_compare_weight=True,
        goal_type=BodyGoalType.CUT,
    )
    assert meta.model_dump(mode="json")["avg_consumed_kcal"] == 1800.5
