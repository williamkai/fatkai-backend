from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.constants import ACTIVITY_MULTIPLIERS, ActivityLevel
from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.shared.base_schema import PageData
from app.shared.security import TokenUser
from app.features.health.repositories.body_metric_log_repo import BodyMetricLogRepository
from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricLatestParams,
    BodyMetricRead,
    BodyMetricSearchParams,
    BodyMetricUpdate,
)
from app.features.user.models.user import User
from app.features.user.repositories.user_repo import UserRepository


class BodyMetricService:
    def __init__(
        self, session: AsyncSession, body_metric_repo: BodyMetricLogRepository, user_repo: UserRepository
    ) -> None:
        self.session = session
        self.body_metric_repo = body_metric_repo
        self.user_repo = user_repo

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

    async def _process_metric_data(self, user: User, data: dict, target_date: date) -> dict:
        """[內部共用] 處理數據繼承與 BMR/TDEE 計算，並快照使用者的目標設定"""
        if data.get("height") is None or data.get("activity_level") is None:
            latest_log = await self.body_metric_repo.get_latest_log(user.id, before_date=target_date)
            if latest_log:
                data["height"] = data.get("height") or latest_log.height
                data["activity_level"] = data.get("activity_level") or latest_log.activity_level

        profile = user.profile
        # 快照飲食目標設定（不論 BMR 是否可算都要存）
        data["goal_type"] = profile.goal_type if profile else "maintain"
        data["calorie_offset"] = profile.calorie_offset if profile else 0

        if not profile or not profile.gender or not profile.birthday:
            data["bmr"] = None
            data["tdee"] = None
            data["target_calories"] = None
            return data

        height = data.get("height")
        activity_level = data.get("activity_level")

        if height and activity_level:
            weight = data.get("weight")
            if weight is None:
                data["bmr"] = None
                data["tdee"] = None
                data["target_calories"] = None
                return data
            age = self._calculate_age(profile.birthday)
            bmr, tdee = self._calculate_tdee(
                weight=weight, height=height, age=age, gender=profile.gender, activity_level=activity_level
            )
            data["bmr"] = bmr
            data["tdee"] = tdee
            data["target_calories"] = round(max(tdee + data["calorie_offset"], bmr), 2)
        else:
            data["bmr"] = None
            data["tdee"] = None
            data["target_calories"] = None

        return data

    async def create_log(self, user_id: int, obj_in: BodyMetricCreate) -> BodyMetricRead:
        target_date = obj_in.record_date or datetime.now(UTC).date()
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)

        if await self.body_metric_repo.get_by_date(user.id, target_date):
            raise ConflictError(message="該日期已存在身體數據紀錄，請使用更新功能。")

        data = obj_in.model_dump(exclude_unset=True, mode="json")
        data["user_id"] = user.id
        data["record_date"] = target_date
        data.setdefault("client_uuid", obj_in.client_uuid)  # default_factory 值不被 exclude_unset 保留

        data = await self._process_metric_data(user, data, target_date)
        body_metric_log = await self.body_metric_repo.create(data)
        await self.session.commit()
        return BodyMetricRead.model_validate(body_metric_log)

    async def search_logs(self, user_id: int, params: BodyMetricSearchParams) -> PageData[BodyMetricRead]:
        page_data_models = await self.body_metric_repo.search_logs(
            user_id=user_id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
        )
        return PageData[BodyMetricRead](
            items=[BodyMetricRead.model_validate(m) for m in page_data_models.items],
            total=page_data_models.total,
            page=page_data_models.page,
            per_page=page_data_models.per_page,
            total_pages=page_data_models.total_pages,
        )

    async def get_latest_log(self, user_id: int, params: BodyMetricLatestParams) -> BodyMetricRead:
        latest_log = await self.body_metric_repo.get_latest_log(user_id=user_id, before_date=params.as_of_date)
        if not latest_log:
            raise NotFoundError("找不到任何身體數據紀錄")

        return BodyMetricRead.model_validate(latest_log)

    async def update_log(self, log_id: int, user_id: int, obj_in: BodyMetricUpdate) -> BodyMetricRead:
        log = await self.body_metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")

        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        if log.user_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="無權修改此紀錄")

        update_data = obj_in.model_dump(exclude_unset=True)
        actual_updates = {k: v for k, v in update_data.items() if getattr(log, k, None) != v}
        if not actual_updates:
            return BodyMetricRead.model_validate(log)

        if any(k in update_data for k in ("weight", "height", "activity_level")):
            merged_data = {
                "weight": update_data.get("weight", log.weight),
                "height": update_data.get("height", log.height),
                "activity_level": update_data.get("activity_level", log.activity_level),
            }
            merged_data = await self._process_metric_data(user, merged_data, log.record_date)
            update_data.update(merged_data)
        body_metric_log = await self.body_metric_repo.update(log_id, update_data)
        await self.session.commit()
        return BodyMetricRead.model_validate(body_metric_log)

    async def delete_log(self, log_id: int, current_user: TokenUser) -> bool:
        log = await self.body_metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")
        if log.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權刪除此紀錄")
        await self.body_metric_repo.delete(log_id)
        await self.session.commit()
        return True
