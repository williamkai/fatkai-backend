"""綁定帳戶目標：依帳戶餘額計算應持久化的 current_amount 與 status（純函式，無 DB）。"""

from decimal import Decimal

from app.shared.constants import FinanceGoalStatus
from app.shared.numeric import decimal_round, to_decimal


def build_linked_goal_sync_update(
    *,
    current_balance: Decimal,
    target_amount: Decimal,
    current_status: str,
) -> dict[str, Decimal | str]:
    """依帳戶餘額與目標金額，產生 goal 應寫入 DB 的 current_amount 與 status。

    archived 狀態不自動變更；僅在 active↔completed 間雙向同步。
    """
    rounded_balance = decimal_round(to_decimal(current_balance), 2)
    rounded_target = to_decimal(target_amount)
    update_data: dict[str, Decimal | str] = {"current_amount": rounded_balance}

    if current_status == FinanceGoalStatus.ARCHIVED.value:
        return update_data

    if rounded_balance >= rounded_target and current_status == FinanceGoalStatus.ACTIVE.value:
        update_data["status"] = FinanceGoalStatus.COMPLETED.value
    elif rounded_balance < rounded_target and current_status == FinanceGoalStatus.COMPLETED.value:
        update_data["status"] = FinanceGoalStatus.ACTIVE.value

    return update_data
