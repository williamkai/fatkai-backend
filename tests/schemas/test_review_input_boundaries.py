"""2026-10-12 審查：輸入邊界與時區契約。"""

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app.features.auth.schemas.auth_schema import GoogleCallbackRequest, LoginRequest, ResendVerificationRequest
from app.features.date_invite.schemas.invite_schema import InviteCreate, InviteUpdate
from app.features.date_invite.schemas.location_schema import LocationCreate, LocationUpdate
from app.features.finance.schemas.transaction_schema import TransactionCreate, TransactionUpdate
from app.features.fitness.schemas.workout_schema import WorkoutSessionCreate, WorkoutSessionUpdate
from app.features.life_calculator.schemas.life_goal_schema import LifeGoalCreate, LifeGoalSearchParams, LifeGoalUpdate
from app.features.nutrition.schemas.food_item_schema import FoodSearchParams
from app.features.user.schemas.admin_schema import SystemModuleUpdate
from app.features.user.schemas.user_schema import UserCreate

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("schema", (LifeGoalCreate, LifeGoalUpdate))
@pytest.mark.parametrize("field", ("person_id", "target_quantity", "current_quantity", "quantity_step"))
@pytest.mark.parametrize("value", (2_147_483_647, 2_147_483_648))
def test_life_goal_integer_given_int32_boundary_will_accept_only_storable_values(
    schema: type[BaseModel], field: str, value: int
) -> None:
    payload = {"title": "目標", "target_quantity": 1, field: value}
    if value > 2_147_483_647:
        with pytest.raises(ValidationError):
            schema.model_validate(payload)
    else:
        assert getattr(schema.model_validate(payload), field) == value


@pytest.mark.parametrize("value", (0, -1, 2_147_483_648))
def test_life_goal_search_given_invalid_person_id_will_reject(value: int) -> None:
    with pytest.raises(ValidationError):
        LifeGoalSearchParams(person_id=value)


@pytest.mark.parametrize("schema", (LifeGoalCreate, LifeGoalUpdate, LocationCreate, LocationUpdate))
@pytest.mark.parametrize("length", (1000, 1001))
def test_note_given_length_boundary_will_accept_only_bounded_text(schema: type[BaseModel], length: int) -> None:
    payload = {"title": "目標", "name": "地點", "note": "字" * length}
    if length > 1000:
        with pytest.raises(ValidationError):
            schema.model_validate(payload)
    else:
        assert schema.model_validate(payload).model_dump()["note"] == "字" * length


@pytest.mark.parametrize(
    ("schema", "payload", "field", "limit"),
    [
        (LoginRequest, {"password": "Secret123", "turnstile_token": "dummy"}, "username", 50),
        (LoginRequest, {"username": "user", "password": "Secret123"}, "turnstile_token", 2048),
        (ResendVerificationRequest, {"email": "a@example.com"}, "turnstile_token", 2048),
        (UserCreate, {"username": "user", "email": "a@example.com", "password": "Secret123"}, "turnstile_token", 2048),
        (GoogleCallbackRequest, {"state": "state"}, "code", 512),
        (GoogleCallbackRequest, {"code": "code"}, "state", 512),
        (SystemModuleUpdate, {}, "description", 1000),
        (FoodSearchParams, {}, "keyword", 100),
    ],
)
def test_input_string_given_overlong_value_will_reject(
    schema: type[BaseModel], payload: dict[str, Any], field: str, limit: int
) -> None:
    assert getattr(schema.model_validate({**payload, field: "a" * limit}), field) == "a" * limit
    with pytest.raises(ValidationError):
        schema.model_validate({**payload, field: "a" * (limit + 1)})


def _invite_payload() -> dict[str, Any]:
    return {
        "title": "邀請",
        "available_start_at": "2099-01-01T00:00:00Z",
        "available_end_at": "2099-01-02T00:00:00Z",
        "expires_at": "2099-01-03T00:00:00Z",
        "locations": [{"location_id": 1}],
    }


def test_invite_given_location_count_boundary_will_reject_excess_candidates() -> None:
    payload = _invite_payload()
    payload["locations"] = [{"location_id": i} for i in range(1, 21)]
    assert len(InviteCreate.model_validate(payload).locations) == 20
    payload["locations"].append({"location_id": 21})
    with pytest.raises(ValidationError):
        InviteCreate.model_validate(payload)


@pytest.mark.parametrize("schema", (InviteCreate, InviteUpdate))
def test_invite_style_given_utf8_size_boundary_will_reject_oversized_json(schema: type[BaseModel]) -> None:
    payload = {**_invite_payload(), "style_extra": {"x": "a" * 16376}}
    assert schema.model_validate(payload).model_dump()["style_extra"] == payload["style_extra"]
    with pytest.raises(ValidationError, match="style_extra"):
        schema.model_validate({**payload, "style_extra": {"x": "a" * 16377}})
    with pytest.raises(ValidationError, match="style_extra"):
        schema.model_validate({**payload, "style_extra": {"x": "字" * 6000}})


@pytest.mark.parametrize("schema", (TransactionCreate, TransactionUpdate))
@pytest.mark.parametrize("instant", ("2026-10-01T00:00:00", "2026-10-01T00:00:00Z", "2026-10-01T08:00:00+08:00"))
def test_transaction_given_datetime_input_will_require_timezone(schema: type[BaseModel], instant: str) -> None:
    payload = {
        "account_id": 1,
        "category_id": 1,
        "transaction_type": "expense",
        "amount": "1",
        "transaction_at": instant,
    }
    if schema is TransactionUpdate:
        payload = {"transaction_at": instant}
    if instant.endswith("00:00:00"):
        with pytest.raises(ValidationError):
            schema.model_validate(payload)
    else:
        assert schema.model_validate(payload).model_dump()["transaction_at"].utcoffset() is not None


@pytest.mark.parametrize("schema", (WorkoutSessionCreate, WorkoutSessionUpdate))
@pytest.mark.parametrize("field", ("start_time", "end_time"))
def test_workout_given_mixed_naive_and_aware_times_will_raise_validation_error(
    schema: type[BaseModel], field: str
) -> None:
    payload = {"start_time": "2026-10-01T00:00:00Z", "end_time": "2026-10-01T01:00:00Z"}
    payload[field] = payload[field].removesuffix("Z")
    with pytest.raises(ValidationError):
        schema.model_validate(payload)
