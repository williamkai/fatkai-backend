from datetime import UTC, datetime
from typing import Any

from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.models import DietLog, FoodItem, User
from app.repositories.diet_log_repo import DietLogRepository
from app.schemas.diet_log_schema import (
    DailySummary,
    DietLogCreate,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogUpdate,
)

# 🔥 引入 FoodItemService，因為我們需要它的 Fork 業務邏輯
from app.services.food_item_service import FoodItemService


class DietLogService:
    def __init__(self, diet_log_repo: DietLogRepository, food_item_service: FoodItemService):
        self.diet_log_repo = diet_log_repo
        self.food_item_service = food_item_service  # 👈 改為依賴 Service

    def _calculate_nutrients(self, serving_count: float, food: FoodItem) -> dict:
        """[內部工具] 根據份數計算總營養素"""
        return {
            "logged_calories": food.calories * serving_count,
            "logged_protein": food.protein * serving_count,
            "logged_fat": food.fat * serving_count,
            "logged_carbs": food.carbohydrates * serving_count,
            "logged_sodium": (food.sodium or 0.0) * serving_count,
        }


    async def create_log(self, user: User, obj_in: DietLogCreate) -> DietLog:
        """新增飲食紀錄 (Wiki 模式：先 Fork 再紀錄)"""

        # 🔥 1. 核心邏輯：呼叫 FoodItemService 執行 Fork 機制
        # 如果食物已經是他的私有物，fork_food 會直接回傳該食物
        # 如果是公開庫的，fork_food 會自動幫他複製一份私有的
        target_food = await self.food_item_service.fork_food(obj_in.food_item_id, user)

        # 2. 準備寫入紀錄 (綁定的是 Fork 後的私有食物 ID)
        data = obj_in.model_dump()
        data["user_id"] = user.id
        data["food_item_id"] = target_food.id  # 👈 綁定私有食物 ID
        data["record_at"] = obj_in.record_at or datetime.now(UTC)

        # 3. 寫入快照 (Snapshot)
        data["snapshot_food_name"] = target_food.name
        data["snapshot_brand"] = target_food.brand
        data["snapshot_unit"] = target_food.serving_unit

        # 4. 計算總營養素
        nutrients = self._calculate_nutrients(obj_in.serving_count, target_food)
        data.update(nutrients)

        # 5. 寫入資料庫
        return await self.diet_log_repo.create(data)


    async def create_logs_batch(self, user: User, obj_in: list[DietLogCreate]) -> list[DietLog]:
        """
        批量新增飲食紀錄
        """
        created_logs = []
        # 💡 依序執行新增，這樣能完美繼承 create_log 內部的 fork 與營養素計算邏輯
        for item in obj_in:
            log = await self.create_log(user, item)
            created_logs.append(log)

        return created_logs


    async def search_logs(
            self,
            user: User,
            params: DietLogSearchParams  # 👈 接收參數物件
    ) -> dict[str, Any]:
        """
        查詢飲食紀錄列表
        """
        return await self.diet_log_repo.search_logs(
            user_id=user.id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
            meal_type=params.meal_type
        )


    async def get_daily_summary(
            self,
            user_id: int,
            params: DietLogSummaryParams  # 👈 改為接收物件
    ) -> DailySummary:
        """
        取得區間飲食統計
        """
        # 轉發參數給 Repo (Repo 還是接收原始型別，保持底層純淨)
        logs = await self.diet_log_repo.get_logs_by_range_unpaginated(
            user_id,
            params.start_date,
            params.end_date
        )

        return DailySummary(
            start_date=params.start_date,
            end_date=params.end_date,
            total_calories=sum(log.logged_calories for log in logs),
            total_protein=sum(log.logged_protein for log in logs),
            total_fat=sum(log.logged_fat for log in logs),
            total_carbohydrates=sum(log.logged_carbs for log in logs),
            total_sodium=sum(log.logged_sodium for log in logs),
            record_count=len(logs)
        )

    async def update_log(self, log_id: int, user: User, obj_in: DietLogUpdate) -> DietLog:
        """更新飲食紀錄 (支援自動重算營養素)"""
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        # 權限檢查
        if log.user_id != user.id and user.role_name != "admin":
            raise AccessDeniedError(message="無權修改此紀錄")

        update_data = obj_in.model_dump(exclude_unset=True)

        # 🔥 如果修改了份數，重新計算營養素
        if "serving_count" in update_data and update_data["serving_count"] != log.serving_count:
            new_count = update_data["serving_count"]
            if log.food_item:
                # 依據綁定的私有食物重算
                nutrients = self._calculate_nutrients(new_count, log.food_item)
                update_data.update(nutrients)
            else:
                # 若私有食物已被使用者刪除，按比例縮放
                ratio = new_count / log.serving_count
                update_data.update({
                    "logged_calories": log.logged_calories * ratio,
                    "logged_protein": log.logged_protein * ratio,
                    "logged_fat": log.logged_fat * ratio,
                    "logged_carbs": log.logged_carbs * ratio,
                    "logged_sodium": log.logged_sodium * ratio,
                })

        return await self.diet_log_repo.update(log_id, update_data)

    async def delete_log(self, log_id: int, user: User) -> bool:
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != user.id and user.role_name != "admin":
            raise AccessDeniedError(message="無權刪除此紀錄")

        return await self.diet_log_repo.delete(log_id)
