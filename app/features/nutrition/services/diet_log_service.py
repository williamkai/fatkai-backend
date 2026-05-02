from datetime import UTC, datetime

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import AccessDeniedError, NotFoundError
from app.shared.base_schema import PageData
from app.shared.security import TokenUser
from app.features.nutrition.models.diet_log import DietLog
from app.features.nutrition.models.food_item import FoodItem
from app.features.nutrition.repositories.diet_log_repo import DietLogRepository
from app.features.nutrition.repositories.food_item_repo import FoodItemRepository
from app.features.nutrition.schemas.diet_log_schema import (
    DailySummary,
    DietLogCreate,
    DietLogRead,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogUpdate,
)
from app.features.user.repositories.user_repo import UserRepository


class DietLogService:
    def __init__(
        self,
        session: AsyncSession,
        diet_log_repo: DietLogRepository,
        food_item_repo: FoodItemRepository,
        user_repo: UserRepository,
    ) -> None:
        self.session = session
        self.diet_log_repo = diet_log_repo
        self.food_item_repo = food_item_repo
        self.user_repo = user_repo

    async def _get_authorized_food(self, food_id: int, current_user: TokenUser) -> FoodItem:
        """[內部共用] 取得食物 ORM 實例並驗證權限"""
        food = await self.food_item_repo.get_by_id(record_id=food_id)
        if not food:
            raise NotFoundError(message="找不到該食物項目")

        if not food.is_public and food.creator_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="您無權查看或修改此私人食物")

        return food

    def _calculate_nutrients(self, serving_count: float, food: FoodItem) -> dict[str, float]:
        """[內部工具] 根據份數計算總營養素"""
        return {
            "logged_calories": food.calories * serving_count,
            "logged_protein": food.protein * serving_count,
            "logged_fat": food.fat * serving_count,
            "logged_carbs": food.carbohydrates * serving_count,
            "logged_sodium": (food.sodium or 0.0) * serving_count,
        }

    async def _prepare_log_data(self, user_id: int, obj_in: DietLogCreate) -> DietLog:
        """單筆建立邏輯，只 flush 不 commit，供批量操作共用"""
        target_food = await self._fork_food(food_id=obj_in.food_item_id, user_id=user_id)

        data = obj_in.model_dump()
        data["user_id"] = user_id
        data["food_item_id"] = target_food.id
        data["record_at"] = obj_in.record_at or datetime.now(UTC)
        data["snapshot_food_name"] = target_food.name
        data["snapshot_brand"] = target_food.brand
        data["snapshot_unit"] = target_food.serving_unit

        nutrients = self._calculate_nutrients(obj_in.serving_count, target_food)
        data.update(nutrients)
        return await self.diet_log_repo.create(data)

    async def create_log(self, user_id: int, obj_in: DietLogCreate) -> DietLogRead:
        diet_log = await self._prepare_log_data(user_id, obj_in)
        await self.session.commit()
        return DietLogRead.model_validate(diet_log)

    async def create_logs_batch(self, user_id: int, obj_in: list[DietLogCreate]) -> list[DietLogRead]:
        """批量新增，整批一個原子操作"""
        diet_logs = []
        for item in obj_in:
            log = await self._prepare_log_data(user_id, item)
            diet_logs.append(log)
        await self.session.commit()
        return [DietLogRead.model_validate(diet_log) for diet_log in diet_logs]

    async def search_logs(self, user_id: int, params: DietLogSearchParams) -> PageData[DietLogRead]:
        page_diet_log_data = await self.diet_log_repo.search_logs(
            user_id=user_id,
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

    async def get_daily_summary(self, user_id: int, params: DietLogSummaryParams) -> PageData[DailySummary]:
        raw_page_data = await self.diet_log_repo.get_daily_summaries_paginated(
            user_id=user_id,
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

    async def update_log(self, log_id: int, current_user: TokenUser, obj_in: DietLogUpdate) -> DietLogRead:
        """更新飲食紀錄 (支援自動重算營養素)"""
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權修改此紀錄")

        update_data = obj_in.model_dump(exclude_unset=True)

        if "serving_count" in update_data and update_data["serving_count"] != log.serving_count:
            new_count = update_data["serving_count"]
            # 避免存取 log.food_item 觸發 async lazy-load（可能造成 MissingGreenlet）。
            # 這裡改用 food_item_id 顯式查詢，缺失時回退到按 ratio 缩放既有快照數值。
            if log.food_item_id is not None:
                food_item = await self._get_authorized_food(log.food_item_id, current_user)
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
        updated = await self.diet_log_repo.update(log_id, update_data)
        await self.session.commit()
        return DietLogRead.model_validate(updated)

    async def delete_log(self, log_id: int, current_user: TokenUser) -> bool:
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != current_user.user_id and not current_user.is_admin:
            raise AccessDeniedError(message="無權刪除此紀錄")

        await self.diet_log_repo.delete(log_id)
        await self.session.commit()
        return True

    async def _fork_food(self, food_id: int, user_id: int) -> FoodItem:
        """
        [業務邏輯] 準備將食物加入飲食紀錄前的處理 (Fork 機制)
        """
        # 1. 取得原始食物
        original_food = await self.food_item_repo.get_by_id(record_id=food_id)
        if not original_food:
            raise NotFoundError(message="找不到該食物項目")
        # 2. 邏輯判斷：如果這已經是「我的」且是「私有的」，直接回傳
        # (代表這已經是之前 Fork 出來或者是你自己建的私有食物)
        if not original_food.is_public and original_food.creator_id == user_id:
            return original_food

        # 3. 邏輯判斷：檢查是否已經 Fork 過這個原始食物
        # (避免每次加入飲食紀錄都產生一個新的 Snapshot)
        existing_fork = await self.food_item_repo.get_forked_item(user_id, original_food.id)
        if existing_fork:
            return existing_fork

        # 4. 資料複製處理 (Data Clone)
        # 使用 SQLAlchemy 的 inspect 來獲取真正的資料表欄位，避免複製到 relationship 或其他屬性
        mapper = inspect(FoodItem)

        # 這些欄位絕對不能複製，必須重設或忽略
        exclude_fields = {"id", "creator_id", "last_editor_id", "parent_id", "is_public", "created_at", "updated_at"}

        # 開始複製：只複製存在於 Table 的欄位
        food_data = {}
        for column in mapper.columns:
            key = column.key
            if key not in exclude_fields:
                food_data[key] = getattr(original_food, key)

        # 5. 覆蓋關鍵業務欄位
        food_data.update(
            {
                "creator_id": user_id,  # 變成我的
                "last_editor_id": user_id,  # 最後編輯者是我
                "parent_id": original_food.id,  # 標記來源 (Foreign Key)
                "is_public": False,  # 🔥 Fork 出來的必定是私有
            }
        )

        # 注意：你的 Model 沒有 images 的欄位複製邏輯
        # Fork 出來的食物預設不會有圖片 (因為圖片是另外一張表 FileResource)
        # 這符合通常的設計 (Snapshot 不一定要佔用圖片空間，或者之後再處理)

        # 6. 呼叫 Repo 建立
        return await self.food_item_repo.create(food_data)
