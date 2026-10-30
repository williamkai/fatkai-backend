"""Finance Goal response衍生欄位測試。"""

from datetime import datetime

import pytest
from pydantic import ValidationError

from app.features.finance.schemas.goal_schema import GoalRead
from app.shared.constants import FinanceGoalStatus
from app.utils.date_utils import now_utc


@pytest.mark.unit
@pytest.mark.parametrize(
    ("current_amount", "target_amount", "expected_percentage"),
    [
        ("-100", "1000", 0.0),
        ("0", "1000", 0.0),
        ("1", "1000", 0.1),
        ("500", "1000", 50.0),
        ("1000", "1000", 100.0),
        ("1500", "1000", 100.0),
        ("100", "0", 0.0),
    ],
)
def test_goal_read_given_balance_and_target_will_clamp_progress_percentage(
    current_amount: str,
    target_amount: str,
    expected_percentage: float,
) -> None:
    now: datetime = now_utc()
    goal = GoalRead.model_validate(
        {
            "id": 1,
            "client_uuid": "11111111-1111-1111-1111-111111111111",
            "name": "測試目標",
            "target_amount": target_amount,
            "current_amount": current_amount,
            "linked_account_id": 7,
            "status": "active",
            "created_at": now,
            "updated_at": now,
        }
    )

    assert goal.progress_percentage == expected_percentage


def _goal_payload(status: str) -> dict[str, object]:
    now: datetime = now_utc()
    return {
        "id": 1,
        "client_uuid": "11111111-1111-1111-1111-111111111111",
        "name": "測試目標",
        "target_amount": "1000",
        "current_amount": "0",
        "linked_account_id": 7,
        "status": status,
        "created_at": now,
        "updated_at": now,
    }


@pytest.mark.unit
@pytest.mark.parametrize("status", ["active", "completed", "archived"])
def test_goal_read_given_valid_status_will_serialize_same_json_value(status: str) -> None:
    goal = GoalRead.model_validate(_goal_payload(status))

    assert goal.status == FinanceGoalStatus(status)
    assert goal.model_dump(mode="json")["status"] == status


@pytest.mark.unit
def test_goal_read_given_unknown_status_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        GoalRead.model_validate(_goal_payload("paused"))


@pytest.mark.unit
def test_goal_read_given_openapi_schema_will_expose_status_enum() -> None:
    status_schema = GoalRead.model_json_schema()["properties"]["status"]
    enum_values = status_schema.get("enum")
    if enum_values is None:
        ref_name = status_schema["$ref"].rsplit("/", 1)[-1]
        enum_values = GoalRead.model_json_schema()["$defs"][ref_name]["enum"]

    assert set(enum_values) == {"active", "completed", "archived"}
