from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Never

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, ConflictError, DatabaseError, NotFoundError
from app.database.postgres import safe_constraint_name
from app.features.health.constants import BODY_METRIC_PLACES, METABOLIC_MAX, TARGET_CALORIES_MAX
from app.features.health.models import BodyMetricLog
from app.features.health.repositories import BodyMetricLogRepository
from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricLatestParams,
    BodyMetricRead,
    BodyMetricSearchParams,
    BodyMetricSyncParams,
    BodyMetricSyncRead,
    BodyMetricUpdate,
)
from app.features.health.types import BodyMetricProfileContext
from app.features.health.utils.numeric import health_numeric_fits
from app.shared.base_schema import PageData
from app.shared.constants import ACTIVITY_MULTIPLIERS, ActivityLevel
from app.shared.numeric import decimal_round, to_decimal
from app.shared.security import TokenUser
from app.utils.date_utils import today_tpe

_CLIENT_UUID_UNIQUE_INDEX = "ix_body_metric_logs_client_uuid"
"""client_uuid 唯一索引名稱（見 migration f651e719bd1c）；用於跟同日重複的
`uq_body_metric_user_date`（見 migration 42e43a3a859e）互相區分成因。"""


class BodyMetricService:
    def __init__(self, session: AsyncSession, body_metric_repo: BodyMetricLogRepository) -> None:
        self.session = session
        self.body_metric_repo = body_metric_repo

    async def create_log(
        self,
        user_id: int,
        profile: BodyMetricProfileContext,
        obj_in: BodyMetricCreate,
    ) -> BodyMetricRead:
        body_metric_log = await self._create_log_uncommitted(user_id, profile, obj_in)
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
        return PageData.from_pagination(
            page_data_models,
            [BodyMetricRead.model_validate(m) for m in page_data_models.items],
        )

    async def sync_logs(self, user_id: int, params: BodyMetricSyncParams) -> PageData[BodyMetricSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動紀錄（含已刪除），供裝置分頁追上伺服器狀態。"""
        page_data_models = await self.body_metric_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_data_models,
            [BodyMetricSyncRead.model_validate(m) for m in page_data_models.items],
        )

    async def get_latest_log(self, user_id: int, params: BodyMetricLatestParams) -> BodyMetricRead:
        cutoff_date = params.as_of_date or today_tpe()
        latest_log = await self.body_metric_repo.get_latest_log(user_id=user_id, before_date=cutoff_date)
        if not latest_log:
            raise NotFoundError("找不到任何身體數據紀錄")

        return BodyMetricRead.model_validate(latest_log)

    async def update_log(
        self,
        log_id: int,
        user_id: int,
        obj_in: BodyMetricUpdate,
        profile: BodyMetricProfileContext,
    ) -> BodyMetricRead:
        body_metric_log = await self._update_log_uncommitted(log_id, user_id, obj_in, profile)
        await self.session.commit()
        return BodyMetricRead.model_validate(body_metric_log)

    async def delete_log(self, log_id: int, current_user: TokenUser) -> bool:
        log = await self.body_metric_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該紀錄")
        if log.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權刪除此紀錄")
        deleted = await self.body_metric_repo.soft_delete(log_id)
        if not deleted:
            raise NotFoundError(message="找不到該紀錄")
        await self.session.commit()
        return True

    async def _create_log_uncommitted(
        self,
        user_id: int,
        profile: BodyMetricProfileContext,
        obj_in: BodyMetricCreate,
    ) -> BodyMetricLog:
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        existing = await self.body_metric_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return existing

        target_date = obj_in.record_date or today_tpe()
        same_date = await self.body_metric_repo.get_by_date(user_id, target_date)
        if same_date:
            # 併發重送：第一筆在上方 client_uuid 查詢之後才 commit 時，同日列即為同一個 client_uuid，冪等回傳。
            if same_date.client_uuid == obj_in.client_uuid:
                return same_date
            raise ConflictError(message="該日期已存在身體數據紀錄，請使用更新功能。")

        data = obj_in.model_dump(exclude_unset=True)
        data.update({"user_id": user_id, "record_date": target_date})
        data.setdefault("client_uuid", obj_in.client_uuid)
        data = await self._process_metric_data(user_id, profile, data, target_date)
        try:
            async with self.session.begin_nested():
                return await self.body_metric_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # race：可能是 client_uuid 被併發請求搶先建立，也可能是日期唯一約束。
                # 先以 client_uuid 回查，能找到就代表是前者（自己的併發重送），冪等回傳既有資源。
                raced = await self.body_metric_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return raced
                # 回查落空：用違反的 constraint／unique index 名稱判斷精確成因，而非直接假設
                # 同日重複——client_uuid 為全站唯一，跨使用者碰撞時 owner-scope 回查必定落空；
                # 只有明確辨識出是 client_uuid 唯一索引時才改用該訊息，
                # 無法辨識 constraint 名稱時維持原本假設（同日重複，最常見成因）。
                if safe_constraint_name(db_err.__cause__) == _CLIENT_UUID_UNIQUE_INDEX:
                    raise ConflictError(message="用戶端識別碼衝突，請重新產生後再試一次。") from db_err
                raise ConflictError(message="該日期已存在身體數據紀錄，請使用更新功能。") from db_err
            raise

    async def _update_log_uncommitted(
        self,
        log_id: int,
        user_id: int,
        obj_in: BodyMetricUpdate,
        profile: BodyMetricProfileContext,
    ) -> BodyMetricLog:
        log = await self.body_metric_repo.get_by_user_and_id_for_update(user_id, log_id)
        if not log:
            await self._raise_update_lookup_error(log_id)

        update_data = obj_in.model_dump(exclude_unset=True)
        if all(getattr(log, key, None) == value for key, value in update_data.items()):
            return log
        await self._merge_metric_updates(user_id, profile, log, obj_in, update_data)
        body_metric_log = await self.body_metric_repo.update(log_id, update_data)
        if body_metric_log is None:
            raise NotFoundError(message="找不到該紀錄")
        return body_metric_log

    async def _raise_update_lookup_error(self, log_id: int) -> Never:
        if await self.body_metric_repo.get_by_id(log_id):
            raise AccessDeniedError(message="無權修改此紀錄")
        raise NotFoundError(message="找不到該紀錄")

    async def _merge_metric_updates(
        self,
        user_id: int,
        profile: BodyMetricProfileContext,
        log: BodyMetricLog,
        obj_in: BodyMetricUpdate,
        update_data: dict[str, Any],
    ) -> None:
        # 直接讀 BodyMetricUpdate 的型別欄位，不再以字串 key 從 dict 取值；
        # weight 的 explicit null 已被 schema 拒絕，height／activity_level 的 null 代表清除
        sent = obj_in.model_fields_set
        sends_height = "height" in sent
        sends_activity = "activity_level" in sent
        if obj_in.weight is None and not sends_height and not sends_activity:
            return
        clears_height = sends_height and obj_in.height is None
        clears_activity = sends_activity and obj_in.activity_level is None
        merged_data: dict[str, Any] = {
            "weight": obj_in.weight if obj_in.weight is not None else log.weight,
            "height": obj_in.height if sends_height else log.height,
            "activity_level": obj_in.activity_level if sends_activity else log.activity_level,
        }
        merged_data = await self._process_metric_data(
            user_id,
            profile,
            merged_data,
            log.record_date,
            plan_goal_type=log.goal_type,
            plan_calorie_offset=log.calorie_offset,
        )
        if clears_height or clears_activity:
            if clears_height:
                merged_data["height"] = None
            if clears_activity:
                merged_data["activity_level"] = None
            merged_data.update({"bmr": None, "tdee": None, "target_calories": None})
        update_data.update(merged_data)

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
        # Mifflin-St Jeor 公式無官方非二元性別 (OTHER) 版本。
        # 當 gender 非 "M" (例如 "F" 或 "OTHER") 時，預設 Fallback 套用女性公式 (-161)。
        bmr = (
            Decimal(10) * w + Decimal("6.25") * h - Decimal(5) * age_d + Decimal(5)
            if gender.upper() == "M"
            else Decimal(10) * w + Decimal("6.25") * h - Decimal(5) * age_d - Decimal(161)
        )

        try:
            multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel(activity_level)]
        except ValueError:
            multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel.SEDENTARY]

        bmr_rounded = decimal_round(bmr, BODY_METRIC_PLACES)
        tdee_rounded = decimal_round(bmr_rounded * to_decimal(multiplier), BODY_METRIC_PLACES)
        self._validate_calculated_capacity(bmr_rounded, METABOLIC_MAX)
        self._validate_calculated_capacity(tdee_rounded, METABOLIC_MAX)
        return bmr_rounded, tdee_rounded

    def _normalize_metric_fields(self, data: dict[str, Any]) -> None:
        """寫入前正規化測量值小數位（對齊 body_metric_logs Numeric）。"""
        if data.get("weight") is not None:
            data["weight"] = decimal_round(to_decimal(data["weight"]), BODY_METRIC_PLACES)
        if data.get("height") is not None:
            data["height"] = decimal_round(to_decimal(data["height"]), BODY_METRIC_PLACES)
        if data.get("body_fat") is not None:
            data["body_fat"] = decimal_round(to_decimal(data["body_fat"]), BODY_METRIC_PLACES)

    async def _process_metric_data(  # noqa:PLR0913
        self,
        user_id: int,
        profile: BodyMetricProfileContext,
        data: dict[str, Any],
        target_date: date,
        *,
        plan_goal_type: str | None = None,
        plan_calorie_offset: int | None = None,
    ) -> dict[str, Any]:
        """處理數據繼承、BMR/TDEE 計算與飲食計畫快照。"""
        self._normalize_metric_fields(data)

        if profile.birthday and target_date < profile.birthday:
            raise BusinessError(message="測量日期不可早於生日")

        await self._inherit_missing_fields(user_id, data, target_date)

        data["goal_type"] = profile.goal_type if plan_goal_type is None else plan_goal_type
        data["calorie_offset"] = profile.calorie_offset if plan_calorie_offset is None else plan_calorie_offset

        self._compute_metabolic_snapshot(profile, data, target_date)
        return data

    async def _inherit_missing_fields(self, user_id: int, data: dict[str, Any], target_date: date) -> None:
        """[內部工具] 補全缺失的身高與活動量欄位（從最新歷史紀錄繼承）。"""
        if data.get("height") is None or data.get("activity_level") is None:
            latest_log = await self.body_metric_repo.get_latest_log(user_id, before_date=target_date)
            if latest_log:
                data["height"] = data.get("height") or latest_log.height
                data["activity_level"] = data.get("activity_level") or latest_log.activity_level

    def _compute_metabolic_snapshot(
        self,
        profile: BodyMetricProfileContext,
        data: dict[str, Any],
        target_date: date,
    ) -> None:
        """[內部工具] 根據個人檔與當前數據計算 BMR、TDEE 與目標熱量快照。"""
        height = data.get("height")
        activity_level = data.get("activity_level")
        weight = data.get("weight")

        # 關鍵條件不齊全時，清空計算欄位並返回
        if not (profile.gender and profile.birthday and height and activity_level and weight is not None):
            data["bmr"] = None
            data["tdee"] = None
            data["target_calories"] = None
            return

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
        target_calories = decimal_round(max(tdee + offset, bmr), 0)
        self._validate_calculated_capacity(target_calories, TARGET_CALORIES_MAX)
        data["target_calories"] = target_calories

    @staticmethod
    def _validate_calculated_capacity(value: Decimal, maximum: Decimal) -> None:
        if not health_numeric_fits(value, maximum):
            raise BusinessError(message="計算結果超出可儲存範圍，請調整身體數據")
