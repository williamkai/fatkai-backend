from dataclasses import dataclass
from datetime import date

from app.shared.constants import BodyGoalType, Gender


@dataclass(frozen=True, slots=True)
class BodyMetricProfileContext:
    """BodyMetric計算所需的Health-owned UserProfile快照輸入。"""

    gender: Gender | None
    birthday: date | None
    goal_type: BodyGoalType
    calorie_offset: int
