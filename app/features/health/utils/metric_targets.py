"""體態快照目標熱量（讀取路徑共用）。"""

from decimal import Decimal

from app.shared.numeric import to_decimal


def calorie_target_from_snapshot(
    target_calories: Decimal | None,
    tdee: Decimal | None,
) -> Decimal | None:
    """與 BodyMetric 寫入結果一致：優先 target_calories，否則 tdee。"""
    val = target_calories or tdee
    return to_decimal(val) if val is not None else None
