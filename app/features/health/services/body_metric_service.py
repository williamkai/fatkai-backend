from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, ConflictError, NotFoundError
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricLatestParams,
    BodyMetricRead,
    BodyMetricSearchParams,
    BodyMetricUpdate,
)
from app.features.user.models import User
from app.shared.base_schema import PageData
from app.shared.constants import ACTIVITY_MULTIPLIERS, ActivityLevel
from app.shared.numeric import decimal_round, to_decimal
from app.shared.security import TokenUser
from app.utils.date_utils import today_tpe


class BodyMetricService:
    def __init__(self, session: AsyncSession, body_metric_repo: BodyMetricLogRepository) -> None:
        self.session = session
        self.body_metric_repo = body_metric_repo

    async def create_log(self, user: User, obj_in: BodyMetricCreate) -> BodyMetricRead:
        target_date = obj_in.record_date or today_tpe()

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

    async def update_log(
        self, log_id: int, current_user: TokenUser, obj_in: BodyMetricUpdate, user: User
    ) -> BodyMetricRead:
        log = await self.body_metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")

        if log.user_id != current_user.user_id:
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
            effective_date = update_data.get("record_date", log.record_date)
            merged_data = await self._process_metric_data(user, merged_data, effective_date)
            update_data.update(merged_data)
        body_metric_log = await self.body_metric_repo.update(log_id, update_data)
        await self.session.commit()
        return BodyMetricRead.model_validate(body_metric_log)

    async def delete_log(self, log_id: int, current_user: TokenUser) -> bool:
        log = await self.body_metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")
        if log.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權刪除此紀錄")
        await self.body_metric_repo.delete(log_id)
        await self.session.commit()
        return True

    def _calculate_age(self, birthday: date, as_of: date | None = None) -> int:
        """計算精準年齡（預設以今天為基準；BMR 快照應傳入紀錄日期）。"""
        reference = as_of or today_tpe()
        return reference.year - birthday.year - ((reference.month, reference.day) < (birthday.month, birthday.day))

    def _calculate_tdee(
        self, weight: Decimal, height: Decimal, age: int, gender: str, activity_level: str
    ) -> tuple[Decimal, Decimal]:
        """
        使用 Mifflin-St Jeor 公式計算 BMR 與 TDEE
        回傳: (BMR, TDEE)
        """
        w = to_decimal(weight)
        h = to_decimal(height)
        age_d = Decimal(age)
        bmr = (
            Decimal(10) * w + Decimal("6.25") * h - Decimal(5) * age_d + Decimal(5)
            if gender.upper() == "M"
            else Decimal(10) * w + Decimal("6.25") * h - Decimal(5) * age_d - Decimal(161)
        )

        try:
            multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel(activity_level)]
        except ValueError:
            multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel.SEDENTARY]

        bmr_rounded = decimal_round(bmr, 2)
        return bmr_rounded, decimal_round(bmr_rounded * Decimal(str(multiplier)), 2)

    def _normalize_metric_fields(self, data: dict) -> None:
        """寫入前正規化測量值小數位（對齊 body_metric_logs Numeric）。"""
        if data.get("weight") is not None:
            data["weight"] = decimal_round(to_decimal(data["weight"]), 2)
        if data.get("height") is not None:
            data["height"] = decimal_round(to_decimal(data["height"]), 2)
        if data.get("body_fat") is not None:
            data["body_fat"] = decimal_round(to_decimal(data["body_fat"]), 2)

    async def _process_metric_data(self, user: User, data: dict, target_date: date) -> dict:
        """[內部共用] 處理數據繼承與 BMR/TDEE 計算，並快照使用者的目標設定"""
        self._normalize_metric_fields(data)
        if data.get("height") is None or data.get("activity_level") is None:
            latest_log = await self.body_metric_repo.get_latest_log(user.id, before_date=target_date)
            if latest_log:
                data["height"] = data.get("height") or latest_log.height
                data["activity_level"] = data.get("activity_level") or latest_log.activity_level

        profile = user.profile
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
            age = self._calculate_age(profile.birthday, target_date)
            bmr, tdee = self._calculate_tdee(
                weight=to_decimal(weight),
                height=to_decimal(height),
                age=age,
                gender=profile.gender,
                activity_level=activity_level,
            )
            data["bmr"] = bmr
            data["tdee"] = tdee
            offset = Decimal(data["calorie_offset"])
            data["target_calories"] = decimal_round(max(tdee + offset, bmr), 0)
        else:
            data["bmr"] = None
            data["tdee"] = None
            data["target_calories"] = None

        return data
