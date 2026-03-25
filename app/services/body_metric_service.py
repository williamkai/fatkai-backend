from datetime import UTC, date, datetime
from typing import Any

from app.core.constants import ACTIVITY_MULTIPLIERS, ActivityLevel
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import BodyMetricLog, User
from app.repositories.body_metric_log_repo import BodyMetricLogRepository
from app.schemas.body_metric_schema import BodyMetricCreate, BodyMetricSearchParams, BodyMetricUpdate


class BodyMetricService:
    def __init__(self, metric_repo: BodyMetricLogRepository) -> None:
        self.metric_repo = metric_repo

    def _calculate_age(self, birthday: date) -> int:
        """計算精準年齡"""
        today = datetime.now(UTC).date()
        return today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))

    def _calculate_tdee(
        self, weight: float, height: float, age: int, gender: str, activity_level: str
    ) -> tuple[float, float]:
        """
        使用 Mifflin-St Jeor 公式計算 BMR 與 TDEE
        回傳: (BMR, TDEE)
        """
        if gender.upper() == "M":
            bmr = (10 * weight) + (6.25 * height) - (5 * age) + 5
        else:
            bmr = (10 * weight) + (6.25 * height) - (5 * age) - 161

        # 從集中管理的常數取得乘數，fallback 到久坐
        try:
            multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel(activity_level)]
        except ValueError:
            multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel.SEDENTARY]

        return round(bmr, 2), round(bmr * multiplier, 2)

    def _ensure_activity_level_string(self, data: dict) -> dict:
        """確保 activity_level 為字串格式（DB 存字串值）"""
        if isinstance(data.get("activity_level"), ActivityLevel):
            data["activity_level"] = data["activity_level"].value
        return data

    async def _process_metric_data(self, user: User, data: dict, target_date: date) -> dict:
        """[內部共用] 處理數據繼承與 BMR/TDEE 計算"""
        if data.get("height") is None or data.get("activity_level") is None:
            latest_log = await self.metric_repo.get_latest_log(user.id, before_date=target_date)
            if latest_log:
                data["height"] = data.get("height") or latest_log.height
                data["activity_level"] = data.get("activity_level") or latest_log.activity_level

        profile = user.profile
        if not profile or not profile.gender or not profile.birthday:
            data["bmr"] = None
            data["tdee"] = None
            return data

        height = data.get("height")
        activity_level = data.get("activity_level")

        if height and activity_level:
            age = self._calculate_age(profile.birthday)
            bmr, tdee = self._calculate_tdee(
                weight=data["weight"], height=height, age=age, gender=profile.gender, activity_level=activity_level
            )
            data["bmr"] = bmr
            data["tdee"] = tdee
        else:
            data["bmr"] = None
            data["tdee"] = None

        return data

    async def create_log(self, user: User, obj_in: BodyMetricCreate) -> BodyMetricLog:
        target_date = obj_in.record_date or datetime.now(UTC).date()

        if await self.metric_repo.get_by_date(user.id, target_date):
            raise ConflictError(message="該日期已存在身體數據紀錄，請使用更新功能。")

        data = obj_in.model_dump(exclude_unset=True)
        self._ensure_activity_level_string(data)
        data["user_id"] = user.id
        data["record_date"] = target_date

        data = await self._process_metric_data(user, data, target_date)
        return await self.metric_repo.create(data)

    async def search_logs(self, user: User, params: BodyMetricSearchParams) -> dict[str, Any]:
        return await self.metric_repo.search_logs(
            user_id=user.id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
        )

    async def update_log(self, log_id: int, user: User, obj_in: BodyMetricUpdate) -> BodyMetricLog:
        log = await self.metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")

        if log.user_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="無權修改此紀錄")

        update_data = obj_in.model_dump(exclude_unset=True)
        self._ensure_activity_level_string(update_data)

        if any(k in update_data for k in ("weight", "height", "activity_level")):
            merged_data = {
                "weight": update_data.get("weight", log.weight),
                "height": update_data.get("height", log.height),
                "activity_level": update_data.get("activity_level", log.activity_level),
            }
            merged_data = await self._process_metric_data(user, merged_data, log.record_date)
            update_data.update(merged_data)

        return await self.metric_repo.update(log_id, update_data)

    async def delete_log(self, log_id: int, user: User) -> bool:
        log = await self.metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")

        if log.user_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="無權刪除此紀錄")

        return await self.metric_repo.delete(log_id)
