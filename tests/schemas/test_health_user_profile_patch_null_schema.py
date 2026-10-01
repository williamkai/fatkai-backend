import pytest
from pydantic import BaseModel, ValidationError

from app.features.health.schemas.body_metric_schema import BodyMetricUpdate
from app.features.user.schemas.user_schema import UserProfileUpdate


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [
        (BodyMetricUpdate, "weight"),
        (UserProfileUpdate, "carbs_ratio"),
        (UserProfileUpdate, "protein_ratio"),
        (UserProfileUpdate, "fat_ratio"),
        (UserProfileUpdate, "goal_type"),
        (UserProfileUpdate, "calorie_offset"),
        # R-018：偏好設定改為不接受 null（省略代表不變，清空請送空陣列）
        (UserProfileUpdate, "preferences"),
    ],
)
def test_patch_schema_given_required_field_is_explicit_null_will_reject(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate({field_name: None})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("schema", "field_name"),
    [
        (BodyMetricUpdate, "height"),
        (BodyMetricUpdate, "body_fat"),
        (BodyMetricUpdate, "activity_level"),
        (UserProfileUpdate, "nickname"),
        (UserProfileUpdate, "purpose"),
        (UserProfileUpdate, "gender"),
        (UserProfileUpdate, "birthday"),
        (UserProfileUpdate, "avatar_url"),
        (UserProfileUpdate, "target_weight_kg"),
    ],
)
def test_patch_schema_given_nullable_field_is_null_will_preserve_clear(
    schema: type[BaseModel],
    field_name: str,
) -> None:
    parsed = schema.model_validate({field_name: None})

    assert field_name in parsed.model_fields_set
    assert getattr(parsed, field_name) is None


@pytest.mark.unit
@pytest.mark.parametrize("schema", [BodyMetricUpdate, UserProfileUpdate])
def test_patch_schema_given_required_fields_are_omitted_will_allow_partial_update(
    schema: type[BaseModel],
) -> None:
    parsed = schema.model_validate({})

    assert parsed.model_fields_set == set()
