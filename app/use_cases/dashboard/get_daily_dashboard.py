from collections import defaultdict
from datetime import date

from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.utils import calorie_target_from_snapshot
from app.features.nutrition.repositories import DietLogRepository
from app.features.nutrition.schemas.diet_log_schema import DietLogRead
from app.features.user.repositories import UserRepository
from app.shared.constants import MealType
from app.use_cases.dashboard.schemas import (
    DailyDietDashboard,
    MacroDetail,
    MacroRatio,
    MealGroupSummary,
    TdeeComparison,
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

    def _build_macro_ratio(self, logs: list[DietLogRead]) -> MacroRatio:
        """計算三大營養素熱量比例"""
        protein_cal = sum(log.logged_protein for log in logs) * 4
        fat_cal = sum(log.logged_fat for log in logs) * 9
        carbs_cal = sum(log.logged_carbs for log in logs) * 4
        total = protein_cal + fat_cal + carbs_cal

        if total == 0:
            return MacroRatio(
                protein_calories=0,
                fat_calories=0,
                carbs_calories=0,
                protein_ratio=0,
                fat_ratio=0,
                carbs_ratio=0,
            )

        return MacroRatio(
            protein_calories=round(protein_cal, 2),
            fat_calories=round(fat_cal, 2),
            carbs_calories=round(carbs_cal, 2),
            protein_ratio=round(protein_cal / total * 100, 1),
            fat_ratio=round(fat_cal / total * 100, 1),
            carbs_ratio=round(carbs_cal / total * 100, 1),
        )

    def _build_macro_detail(self, consumed: float, target: float) -> MacroDetail:
        remaining = round(target - consumed, 2)
        return MacroDetail(
            target=round(target, 2),
            consumed=round(consumed, 2),
            remaining=remaining,
            is_excess=remaining < 0,
        )

    def _build_tdee_comparison(
        self, logs: list[DietLogRead], tdee: float, protein_ratio: int, fat_ratio: int, carbs_ratio: int
    ) -> TdeeComparison:
        """計算 TDEE 對比數據"""
        total_calories = sum(log.logged_calories for log in logs)
        total_protein = sum(log.logged_protein for log in logs)
        total_fat = sum(log.logged_fat for log in logs)
        total_carbs = sum(log.logged_carbs for log in logs)

        # 根據 TDEE 與營養素比例換算目標克數
        protein_target = (tdee * protein_ratio / 100) / 4
        fat_target = (tdee * fat_ratio / 100) / 9
        carbs_target = (tdee * carbs_ratio / 100) / 4

        return TdeeComparison(
            has_tdee=True,
            calories=self._build_macro_detail(total_calories, tdee),
            protein=self._build_macro_detail(total_protein, protein_target),
            fat=self._build_macro_detail(total_fat, fat_target),
            carbs=self._build_macro_detail(total_carbs, carbs_target),
        )

    def _build_meal_groups(self, logs: list[DietLogRead]) -> list[MealGroupSummary]:
        """依餐別分組"""
        grouped: dict[MealType, list[DietLogRead]] = defaultdict(list)
        for log in logs:
            grouped[log.meal_type].append(log)

        return [
            MealGroupSummary(
                meal_type=meal_type,
                total_calories=round(sum(log.logged_calories for log in meal_logs), 2),
                logs=meal_logs,
            )
            for meal_type, meal_logs in grouped.items()
        ]

    async def execute(self, user_id: int, target_date: date) -> DailyDietDashboard:
        # 1. 查當日所有飲食紀錄
        raw_logs = await self.diet_log_repo.get_logs_by_date(user_id=user_id, target_date=target_date)
        logs = [DietLogRead.model_validate(log) for log in raw_logs]

        # 2. 查最近一筆身體數據（拿 target_calories 或 tdee）
        latest_metric = await self.body_metric_repo.get_latest_log(user_id=user_id, before_date=target_date)

        # 3. 組裝
        meal_groups = self._build_meal_groups(logs)
        macro_ratio = self._build_macro_ratio(logs)

        tdee_comparison = None
        calorie_target = (
            calorie_target_from_snapshot(latest_metric.target_calories, latest_metric.tdee)
            if latest_metric
            else None
        )
        if latest_metric and calorie_target:
            # 只有在需要 TDEE 對比時才查 UserProfile (macro ratio)
            user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
            profile = user.profile
            protein_ratio = profile.protein_ratio if profile else 20
            fat_ratio = profile.fat_ratio if profile else 30
            carbs_ratio = profile.carbs_ratio if profile else 50
            tdee_comparison = self._build_tdee_comparison(
                logs=logs,
                tdee=calorie_target,
                protein_ratio=protein_ratio,
                fat_ratio=fat_ratio,
                carbs_ratio=carbs_ratio,
            )

        return DailyDietDashboard(
            target_date=target_date,
            meal_groups=meal_groups,
            macro_ratio=macro_ratio,
            tdee_comparison=tdee_comparison,
        )
