"""體態快照目標熱量（讀取路徑共用）。"""


def calorie_target_from_snapshot(target_calories: float | None, tdee: float | None) -> float | None:
    """與 BodyMetric 寫入結果一致：優先 target_calories，否則 tdee。"""
    return target_calories or tdee
