"""體態快照目標熱量（讀取路徑共用）。"""

from decimal import Decimal

from app.shared.numeric import to_decimal


def calorie_target_from_snapshot(
    target_calories: Decimal | None,
    tdee: Decimal | None,
) -> Decimal | None:
    """與 BodyMetric 寫入結果一致：優先 target_calories，否則 tdee。

    用 `is not None` 而非 truthiness：`Decimal(0)` 是極端輸入下的合法計算結果，不可被當成未設定。
    """
    val = target_calories if target_calories is not None else tdee
    return to_decimal(val) if val is not None else None
