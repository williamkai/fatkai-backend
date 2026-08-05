"""Finance Goal response衍生欄位測試。"""

from datetime import datetime

import pytest

from app.features.finance.schemas.goal_schema import GoalRead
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
