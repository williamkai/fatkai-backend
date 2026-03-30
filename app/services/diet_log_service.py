# app/services/diet_log_service.py
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.models import FoodItem
from app.repositories import DietLogRepository, UserRepository
from app.schemas.base import PageData
from app.schemas.diet_log_schema import (
    DailySummary,
    DietLogCreate,
    DietLogRead,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogUpdate,
)
from app.services.food_item_service import FoodItemService


class DietLogService:
    def __init__(
        self,
        db: AsyncSession,
        diet_log_repo: DietLogRepository,
        user_repo: UserRepository,
        food_item_service: FoodItemService,
    ) -> None:
        self._db = db
        self.diet_log_repo = diet_log_repo
        self.user_repo = user_repo
        self.food_item_service = food_item_service

    def _calculate_nutrients(self, serving_count: float, food: FoodItem) -> dict:
        """[內部工具] 根據份數計算總營養素"""
        return {
            "logged_calories": food.calories * serving_count,
            "logged_protein": food.protein * serving_count,
            "logged_fat": food.fat * serving_count,
            "logged_carbs": food.carbohydrates * serving_count,
            "logged_sodium": (food.sodium or 0.0) * serving_count,
        }

    async def create_log(self, user_uuid: str, obj_in: DietLogCreate) -> DietLogRead:
        """新增飲食紀錄 (Wiki 模式：先 Fork 再紀錄)"""
        user = await self.user_repo.get_by_uuid(user_uuid)
        target_food = await self.food_item_service.fork_food(obj_in.food_item_id, user)

        data = obj_in.model_dump()
        data["user_id"] = user.id
        data["food_item_id"] = target_food.id
        data["record_at"] = obj_in.record_at or datetime.now(UTC)

        data["snapshot_food_name"] = target_food.name
        data["snapshot_brand"] = target_food.brand
        data["snapshot_unit"] = target_food.serving_unit

        nutrients = self._calculate_nutrients(obj_in.serving_count, target_food)
        data.update(nutrients)
        diet_log = await self.diet_log_repo.create(data)

        return DietLogRead.model_validate(diet_log)

    async def create_logs_batch(self, user_uuid: str, obj_in: list[DietLogCreate]) -> list[DietLogRead]:
        """批量新增飲食紀錄（整批為一個原子操作，任一筆失敗則全部回滾）"""
        created_logs = []
        for item in obj_in:
            log = await self.create_log(user_uuid, item)
            created_logs.append(log)
        return created_logs

    async def search_logs(self, user_uuid: str, params: DietLogSearchParams) -> PageData[DietLogRead]:
        user = await self.user_repo.get_by_uuid(user_uuid)
        page_diet_log_data = await self.diet_log_repo.search_logs(
            user_id=user.id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
            meal_type=params.meal_type,
        )
        return PageData[DietLogRead](
            items=[DietLogRead.model_validate(m) for m in page_diet_log_data.items],
            total=page_diet_log_data.total,
            page=page_diet_log_data.page,
            per_page=page_diet_log_data.per_page,
            total_pages=page_diet_log_data.total_pages,
        )

    async def get_daily_summary(self, user_uuid: str, params: DietLogSummaryParams) -> PageData[DailySummary]:
        user = await self.user_repo.get_by_uuid(user_uuid)
        raw_page_data = await self.diet_log_repo.get_daily_summaries_paginated(
            user_id=user.id,
            start_date=params.start_date,
            end_date=params.end_date,
            page=params.page,
            per_page=params.per_page,
        )
        summary_items = [DailySummary.model_validate(item) for item in raw_page_data.items]
        return PageData[DailySummary](
            items=summary_items,
            total=raw_page_data.total,
            page=raw_page_data.page,
            per_page=raw_page_data.per_page,
            total_pages=raw_page_data.total_pages,
        )

    async def update_log(self, log_id: int, user_uuid: str, obj_in: DietLogUpdate) -> DietLogRead:
        """更新飲食紀錄 (支援自動重算營養素)"""
        user = await self.user_repo.get_by_uuid(user_uuid)
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="無權修改此紀錄")

        update_data = obj_in.model_dump(exclude_unset=True)

        if "serving_count" in update_data and update_data["serving_count"] != log.serving_count:
            new_count = update_data["serving_count"]
            # 避免存取 log.food_item 觸發 async lazy-load（可能造成 MissingGreenlet）。
            # 這裡改用 food_item_id 顯式查詢，缺失時回退到按 ratio 缩放既有快照數值。
            if log.food_item_id is not None:
                food_item = await self.food_item_service._get_authorized_food(log.food_item_id, user)
                nutrients = self._calculate_nutrients(new_count, food_item)
                update_data.update(nutrients)
            else:
                ratio = new_count / log.serving_count
                update_data.update(
                    {
                        "logged_calories": log.logged_calories * ratio,
                        "logged_protein": log.logged_protein * ratio,
                        "logged_fat": log.logged_fat * ratio,
                        "logged_carbs": log.logged_carbs * ratio,
                        "logged_sodium": log.logged_sodium * ratio,
                    }
                )
        updata = await self.diet_log_repo.update(log_id, update_data)
        return DietLogRead.model_validate(updata)

    async def delete_log(self, log_id: int, user_uuid: str) -> bool:
        user = await self.user_repo.get_by_uuid(user_uuid)
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="無權刪除此紀錄")

        return await self.diet_log_repo.delete(log_id)
