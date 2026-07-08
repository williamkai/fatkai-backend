"""build_linked_goal_sync_update 單元測試（M-01 雙向 status 語意）。"""

from decimal import Decimal

import pytest

from app.features.finance.utils.linked_goal_sync import build_linked_goal_sync_update
from app.shared.constants import FinanceGoalStatus


@pytest.mark.unit
def test_build_linked_goal_sync_given_active_and_reached_target_will_complete() -> None:
    result = build_linked_goal_sync_update(
        current_balance=Decimal("5000.00"),
        target_amount=Decimal("5000.00"),
        current_status=FinanceGoalStatus.ACTIVE.value,
    )
    assert result["current_amount"] == Decimal("5000.00")
    assert result["status"] == FinanceGoalStatus.COMPLETED.value


@pytest.mark.unit
def test_build_linked_goal_sync_given_completed_and_below_target_will_revert_active() -> None:
    result = build_linked_goal_sync_update(
        current_balance=Decimal("3000.00"),
        target_amount=Decimal("5000.00"),
        current_status=FinanceGoalStatus.COMPLETED.value,
    )
    assert result["current_amount"] == Decimal("3000.00")
    assert result["status"] == FinanceGoalStatus.ACTIVE.value


@pytest.mark.unit
def test_build_linked_goal_sync_given_archived_will_not_change_status() -> None:
    result = build_linked_goal_sync_update(
        current_balance=Decimal("1000.00"),
        target_amount=Decimal("5000.00"),
        current_status=FinanceGoalStatus.ARCHIVED.value,
    )
    assert result["current_amount"] == Decimal("1000.00")
    assert "status" not in result


@pytest.mark.unit
def test_build_linked_goal_sync_given_active_and_below_target_will_stay_active() -> None:
    result = build_linked_goal_sync_update(
        current_balance=Decimal("2000.00"),
        target_amount=Decimal("5000.00"),
        current_status=FinanceGoalStatus.ACTIVE.value,
    )
    assert result["current_amount"] == Decimal("2000.00")
    assert "status" not in result
