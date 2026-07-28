from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.utils import calorie_target_from_snapshot
from app.features.nutrition.repositories import DietLogRepository
from app.features.nutrition.schemas.diet_log_schema import DietLogRead
from app.features.user.repositories import UserRepository
from app.shared.constants import MealType
from app.shared.numeric import decimal_round, to_decimal
from app.use_cases.dashboard.schemas import (
    DailyDietDashboard,
    MacroDetail,
    MacroRatio,
    MealGroupSummary,
    NutritionTargetComparison,
)


class GetDailyDashboardUseCase:
    def __init__(
        self,
        diet_log_repo: DietLogRepository,
        body_metric_repo: BodyMetricLogRepository,
        user_repo: UserRepository,
    ) -> None:
        self.diet_log_repo = diet_log_repo
        self.body_metric_repo = body_metric_repo
        self.user_repo = user_repo

    async def execute(self, user_id: int, target_date: date) -> DailyDietDashboard:
        raw_logs = await self.diet_log_repo.get_logs_by_date(
            user_id=user_id,
            target_date=target_date,
        )
        # latest_metric 與 profile 依序緊鄰讀取（中間不夾任何運算），縮小兩者跨SELECT讀到
        # 不同時間點資料的窗口；兩者分屬Health／User feature，無法合併成單一query又不跨界
        # 引用對方model，此為架構邊界內可行的最小一致性修復（M-SP2-B04-03）。
        latest_metric = await self.body_metric_repo.get_latest_log(
            user_id=user_id,
            before_date=target_date,
        )
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        logs = [DietLogRead.model_validate(log) for log in raw_logs]

        meal_groups = _build_meal_groups(logs)
        macro_ratio = _build_macro_ratio(logs)

        nutrition_target_comparison = None
        calorie_target = (
            calorie_target_from_snapshot(
                latest_metric.target_calories,
                latest_metric.tdee,
            )
            if latest_metric
            else None
        )

        if calorie_target is not None:
            profile = user.profile

            protein_ratio = profile.protein_ratio if profile else 20
            fat_ratio = profile.fat_ratio if profile else 30
            carbs_ratio = profile.carbs_ratio if profile else 50

            nutrition_target_comparison = _build_nutrition_target_comparison(
                logs=logs,
                calorie_target=calorie_target,
                protein_ratio=protein_ratio,
                fat_ratio=fat_ratio,
                carbs_ratio=carbs_ratio,
            )

        return DailyDietDashboard(
            target_date=target_date,
            meal_groups=meal_groups,
            macro_ratio=macro_ratio,
            nutrition_target_comparison=nutrition_target_comparison,
        )


def _build_macro_ratio(logs: list[DietLogRead]) -> MacroRatio:
    """計算三大營養素熱量比例"""
    protein_cal = sum((to_decimal(log.logged_protein) for log in logs), Decimal("0")) * 4
    fat_cal = sum((to_decimal(log.logged_fat) for log in logs), Decimal("0")) * 9
    carbs_cal = sum((to_decimal(log.logged_carbs) for log in logs), Decimal("0")) * 4
    total = protein_cal + fat_cal + carbs_cal

    if total == 0:
        return MacroRatio(
            protein_calories=Decimal("0"),
            fat_calories=Decimal("0"),
            carbs_calories=Decimal("0"),
            protein_ratio=0.0,
            fat_ratio=0.0,
            carbs_ratio=0.0,
        )

    hundred = Decimal(100)
    return MacroRatio(
        protein_calories=decimal_round(protein_cal, 2),
        fat_calories=decimal_round(fat_cal, 2),
        carbs_calories=decimal_round(carbs_cal, 2),
        protein_ratio=float(decimal_round(protein_cal / total * hundred, 1)),
        fat_ratio=float(decimal_round(fat_cal / total * hundred, 1)),
        carbs_ratio=float(decimal_round(carbs_cal / total * hundred, 1)),
    )


def _build_macro_detail(consumed: Decimal, target: Decimal) -> MacroDetail:
    c = to_decimal(consumed)
    t = to_decimal(target)
    remaining = decimal_round(t - c, 2)
    return MacroDetail(
        target=decimal_round(t, 2),
        consumed=decimal_round(c, 2),
        remaining=remaining,
        is_excess=remaining < 0,
    )


def _build_nutrition_target_comparison(
    logs: list[DietLogRead],
    calorie_target: Decimal,
    protein_ratio: int,
    fat_ratio: int,
    carbs_ratio: int,
) -> NutritionTargetComparison:
    """計算當日攝取與飲食計畫目標的差額。"""
    calorie_target_value = to_decimal(calorie_target)

    total_calories = sum((to_decimal(log.logged_calories) for log in logs), Decimal("0"))
    total_protein = sum((to_decimal(log.logged_protein) for log in logs), Decimal("0"))
    total_fat = sum((to_decimal(log.logged_fat) for log in logs), Decimal("0"))
    total_carbs = sum((to_decimal(log.logged_carbs) for log in logs), Decimal("0"))

    hundred = Decimal(100)
    protein_target = decimal_round(calorie_target_value * Decimal(protein_ratio) / hundred / 4, 2)
    fat_target = decimal_round(calorie_target_value * Decimal(fat_ratio) / hundred / 9, 2)
    carbs_target = decimal_round(calorie_target_value * Decimal(carbs_ratio) / hundred / 4, 2)

    return NutritionTargetComparison(
        calories=_build_macro_detail(total_calories, calorie_target_value),
        protein=_build_macro_detail(total_protein, protein_target),
        fat=_build_macro_detail(total_fat, fat_target),
        carbs=_build_macro_detail(total_carbs, carbs_target),
    )


def _build_meal_groups(logs: list[DietLogRead]) -> list[MealGroupSummary]:
    """依餐別分組"""
    grouped: dict[MealType, list[DietLogRead]] = defaultdict(list)
    for log in logs:
        grouped[log.meal_type].append(log)

    return [
        MealGroupSummary(
            meal_type=meal_type,
            total_calories=decimal_round(
                sum((to_decimal(log.logged_calories) for log in meal_logs), Decimal("0")),
                2,
            ),
            logs=meal_logs,
        )
        for meal_type, meal_logs in grouped.items()
    ]
