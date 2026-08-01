from calendar import monthrange
from collections import defaultdict
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, BusinessError, DatabaseError, NotFoundError
from app.features.nutrition.constants import LOGGED_NUTRIENT_MAXIMUMS, PLACES_SERVING
from app.features.nutrition.models import DietLog, FoodItem
from app.features.nutrition.repositories import DietLogRepository, FoodItemRepository
from app.features.nutrition.schemas.diet_log_schema import (
    DailySummary,
    DietLogAnalyticsDailyRow,
    DietLogAnalyticsMonthBucket,
    DietLogAnalyticsParams,
    DietLogAnalyticsRangeMeta,
    DietLogAnalyticsResponse,
    DietLogAnalyticsStats,
    DietLogCreate,
    DietLogRead,
    DietLogSearchParams,
    DietLogSummaryParams,
    DietLogSyncParams,
    DietLogSyncRead,
    DietLogUpdate,
)
from app.features.nutrition.utils import nutrition_numeric_fits, round_logged_nutrients
from app.shared.base_schema import PageData
from app.shared.numeric import decimal_round, to_decimal
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


class DietLogService:
    def __init__(
        self,
        session: AsyncSession,
        diet_log_repo: DietLogRepository,
        food_item_repo: FoodItemRepository,
    ) -> None:
        self.session = session
        self.diet_log_repo = diet_log_repo
        self.food_item_repo = food_item_repo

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
        return PageData.from_pagination(
            page_diet_log_data,
            [DietLogRead.model_validate(m) for m in page_diet_log_data.items],
        )

    async def sync_logs(self, user_id: int, params: DietLogSyncParams) -> PageData[DietLogSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動紀錄（含已刪除），供裝置分頁追上伺服器狀態。"""
        page_diet_log_data = await self.diet_log_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_diet_log_data,
            [DietLogSyncRead.model_validate(m) for m in page_diet_log_data.items],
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
        return PageData.from_pagination(raw_page_data, summary_items)

    async def update_log(self, log_id: int, current_user: TokenUser, obj_in: DietLogUpdate) -> DietLogRead:
        """更新飲食紀錄 (支援自動重算營養素)"""
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權修改此紀錄")

        update_data = obj_in.model_dump(exclude_unset=True)

        if "serving_count" in update_data and update_data["serving_count"] != log.serving_count:
            new_count = decimal_round(to_decimal(update_data["serving_count"]), PLACES_SERVING)
            update_data["serving_count"] = new_count
            # 避免存取 log.food_item 觸發 async lazy-load（可能造成 MissingGreenlet）。
            # 這裡改用 food_item_id 顯式查詢，缺失時回退到按 ratio 缩放既有快照數值。
            if log.food_item_id is not None:
                food_item = await self._get_authorized_food(log.food_item_id, current_user)
                nutrients = self._calculate_nutrients(new_count, food_item)
                update_data.update(nutrients)
            else:
                ratio = new_count / to_decimal(log.serving_count)
                scaled = self._round_and_validate_logged_nutrients(
                    {
                        "logged_calories": to_decimal(log.logged_calories) * ratio,
                        "logged_protein": to_decimal(log.logged_protein) * ratio,
                        "logged_fat": to_decimal(log.logged_fat) * ratio,
                        "logged_carbs": to_decimal(log.logged_carbs) * ratio,
                        "logged_sodium": to_decimal(log.logged_sodium) * ratio,
                    }
                )
                update_data.update(scaled)
        updated = await self.diet_log_repo.update(log_id, update_data)
        if updated is None:
            raise NotFoundError(message="找不到該飲食紀錄")
        await self.session.commit()
        return DietLogRead.model_validate(updated)

    async def delete_log(self, log_id: int, current_user: TokenUser) -> bool:
        log = await self.diet_log_repo.get_by_id(log_id)
        if not log:
            raise NotFoundError(message="找不到該飲食紀錄")

        if log.user_id != current_user.user_id:
            raise AccessDeniedError(message="無權刪除此紀錄")

        deleted = await self.diet_log_repo.soft_delete(log_id)
        if not deleted:
            raise NotFoundError(message="找不到該飲食紀錄")
        await self.session.commit()
        return True

    async def get_diet_log_analytics(self, user_id: int, params: DietLogAnalyticsParams) -> DietLogAnalyticsResponse:
        """飲食分析：區間內每日列 + 區間平均 + 依月彙總（不分頁）。"""
        rows = await self.diet_log_repo.get_daily_summary_rows(
            user_id=user_id, start_date=params.start_date, end_date=params.end_date
        )
        daily = [
            DietLogAnalyticsDailyRow(
                target_date=r.target_date,
                total_calories=r.total_calories,
                total_protein=r.total_protein,
                total_fat=r.total_fat,
                total_carbohydrates=r.total_carbohydrates,
                total_sodium=r.total_sodium,
            )
            for r in rows
        ]
        meta = self._build_range_meta(params.start_date, params.end_date, len(daily))

        if not daily:
            return DietLogAnalyticsResponse(meta=meta, daily=[], stats=DietLogAnalyticsStats(), by_month=[])

        stats = self._build_stats(daily)
        by_month = self._build_by_month(params.start_date, params.end_date, daily)
        return DietLogAnalyticsResponse(meta=meta, daily=daily, stats=stats, by_month=by_month)

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_authorized_food(self, food_id: int, current_user: TokenUser) -> FoodItem:
        """[內部共用] 取得食物 ORM 實例並驗證權限"""
        food = await self.food_item_repo.get_by_id(record_id=food_id)
        if not food:
            raise NotFoundError(message="找不到該食物項目")

        if not food.is_public and food.creator_id != current_user.user_id:
            raise AccessDeniedError(message="您無權查看或修改此私人食物")

        return food

    def _calculate_nutrients(self, serving_count: Decimal, food: FoodItem) -> dict[str, Decimal]:
        """[內部工具] 根據份數計算總營養素（寫入前依欄位語意 round）"""
        count = to_decimal(serving_count)
        raw = {
            "logged_calories": to_decimal(food.calories) * count,
            "logged_protein": to_decimal(food.protein) * count,
            "logged_fat": to_decimal(food.fat) * count,
            "logged_carbs": to_decimal(food.carbohydrates) * count,
            "logged_sodium": to_decimal(food.sodium or 0) * count,
        }
        return self._round_and_validate_logged_nutrients(raw)

    @staticmethod
    def _round_and_validate_logged_nutrients(raw: dict[str, Decimal]) -> dict[str, Decimal]:
        """依欄位 scale round，並在寫入 DietLog Snapshot 前檢查 capacity。"""
        rounded = round_logged_nutrients(raw)
        for field, value in rounded.items():
            if not nutrition_numeric_fits(value, LOGGED_NUTRIENT_MAXIMUMS[field]):
                raise BusinessError(message="攝取份數使營養素總量超出可儲存範圍，請調整份數")
        return rounded

    async def _fork_food(self, food_id: int, user_id: int) -> FoodItem:
        """
        [業務邏輯] 準備將食物加入飲食紀錄前的處理 (Fork 機制)
        """
        # 1. 取得原始食物
        original_food = await self.food_item_repo.get_by_id_for_update(record_id=food_id)
        if not original_food:
            raise NotFoundError(message="找不到該食物項目")
        # 2. 私人食物：非建立者拒絕（IDOR 防護）；本人的直接回傳（已 Fork 或自建）
        if not original_food.is_public:
            if original_food.creator_id != user_id:
                raise AccessDeniedError(message="您無權使用此私人食物")
            return original_food

        # 3. 邏輯判斷：檢查是否已經 Fork 過這個原始食物
        # (避免每次加入飲食紀錄都產生一個新的 Snapshot)
        existing_fork = await self.food_item_repo.get_forked_item_for_update(user_id, original_food.id)
        if existing_fork:
            return existing_fork

        # 4. 資料複製處理 (Data Clone)
        # 使用 SQLAlchemy 的 inspect 來獲取真正的資料表欄位，避免複製到 relationship 或其他屬性
        mapper = inspect(FoodItem)

        # 這些欄位絕對不能複製，必須重設或忽略
        exclude_fields = {
            "id",
            "creator_id",
            "last_editor_id",
            "parent_id",
            "is_public",
            "created_at",
            "updated_at",
            "deleted_at",
            "client_uuid",
        }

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
                "client_uuid": uuid4(),
            }
        )

        # image_file_id 刻意隨 Public FoodItem 複製，讓新 Fork 直接共用同一個 FileResource。

        # 6. 呼叫 Repo 建立（SAVEPOINT + UNIQUE 衝突時冪等回傳既有 fork，M-11）
        try:
            async with self.session.begin_nested():
                return await self.food_item_repo.create(food_data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                existing_fork = await self.food_item_repo.get_forked_item_for_update(user_id, original_food.id)
                if existing_fork:
                    return existing_fork
            raise

    async def _prepare_log_data(self, user_id: int, obj_in: DietLogCreate) -> DietLog:
        """單筆建立邏輯，只 flush 不 commit，供批量操作共用"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源。
        # 必須排在 _fork_food 之前 —— 冪等重送不該再跑一次 Fork 判斷。
        existing = await self.diet_log_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return existing

        target_food = await self._fork_food(food_id=obj_in.food_item_id, user_id=user_id)

        data = obj_in.model_dump()
        rounded_count = decimal_round(to_decimal(obj_in.serving_count), PLACES_SERVING)
        data["serving_count"] = rounded_count
        data["user_id"] = user_id
        data["food_item_id"] = target_food.id
        data["record_at"] = obj_in.record_at or now_utc()
        data["snapshot_food_name"] = target_food.name
        data["snapshot_brand"] = target_food.brand
        data["snapshot_unit"] = target_food.serving_unit
        data.setdefault("client_uuid", obj_in.client_uuid)

        nutrients = self._calculate_nutrients(rounded_count, target_food)
        data.update(nutrients)

        # SAVEPOINT：create_logs_batch 在同一個 session 內多筆連續 flush，
        # 若其中一筆因 client_uuid race 撞到 IntegrityError，沒有 begin_nested()
        # 會讓整個 session 進入 aborted 狀態，連帶影響批次中其他已 flush 成功的項目。
        try:
            async with self.session.begin_nested():
                return await self.diet_log_repo.create(data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # diet_logs 除了 client_uuid 沒有其他唯一約束，IntegrityError 只可能是 race。
                raced = await self.diet_log_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return raced
            raise

    def _calendar_days_in_month_overlap(self, range_start: date, range_end: date, year: int, month: int) -> int:
        """查詢區間與指定曆月交集的曆日數（含首尾）。"""
        month_first = date(year, month, 1)
        dim = monthrange(year, month)[1]
        month_last = date(year, month, dim)
        overlap_start = max(range_start, month_first)
        overlap_end = min(range_end, month_last)
        if overlap_start > overlap_end:
            return 0
        return (overlap_end - overlap_start).days + 1

    def _build_range_meta(self, start: date, end: date, logged_day_count: int) -> DietLogAnalyticsRangeMeta:
        """根據查詢區間與實際記錄天數，組出覆蓋率 meta。"""
        calendar_day_count = (end - start).days + 1
        return DietLogAnalyticsRangeMeta(
            start_date=start,
            end_date=end,
            calendar_day_count=calendar_day_count,
            logged_day_count=logged_day_count,
            log_coverage_ratio=self._coverage_ratio(logged_day_count, calendar_day_count),
        )

    def _build_stats(self, daily: list[DietLogAnalyticsDailyRow]) -> DietLogAnalyticsStats:
        """計算區間內各營養素每記錄日平均。"""
        return DietLogAnalyticsStats(
            avg_calories_per_logged_day=self._average(daily, lambda row: row.total_calories),
            avg_protein_per_logged_day=self._average(daily, lambda row: row.total_protein),
            avg_fat_per_logged_day=self._average(daily, lambda row: row.total_fat),
            avg_carbohydrates_per_logged_day=self._average(daily, lambda row: row.total_carbohydrates),
            avg_sodium_per_logged_day=self._average(daily, lambda row: row.total_sodium),
        )

    def _build_by_month(
        self, start: date, end: date, daily: list[DietLogAnalyticsDailyRow]
    ) -> list[DietLogAnalyticsMonthBucket]:
        """將每日資料依月份分組，計算各月的覆蓋率與營養素平均。"""
        by_month_map: dict[tuple[int, int], list[DietLogAnalyticsDailyRow]] = defaultdict(list)
        for d in daily:
            by_month_map[(d.target_date.year, d.target_date.month)].append(d)

        buckets: list[DietLogAnalyticsMonthBucket] = []
        for year, month in sorted(by_month_map.keys()):
            month_days = by_month_map[(year, month)]
            cal_days = self._calendar_days_in_month_overlap(start, end, year, month)
            ld = len(month_days)

            buckets.append(
                DietLogAnalyticsMonthBucket(
                    year=year,
                    month=month,
                    calendar_day_count=cal_days,
                    logged_day_count=ld,
                    log_coverage_ratio=self._coverage_ratio(ld, cal_days),
                    avg_calories_per_logged_day=self._average(month_days, lambda row: row.total_calories),
                    avg_protein_per_logged_day=self._average(month_days, lambda row: row.total_protein),
                    avg_fat_per_logged_day=self._average(month_days, lambda row: row.total_fat),
                    avg_carbohydrates_per_logged_day=self._average(month_days, lambda row: row.total_carbohydrates),
                    avg_sodium_per_logged_day=self._average(month_days, lambda row: row.total_sodium),
                )
            )
        return buckets

    @staticmethod
    def _average(
        daily: list[DietLogAnalyticsDailyRow],
        selector: Callable[[DietLogAnalyticsDailyRow], Decimal],
    ) -> Decimal | None:
        if not daily:
            return None
        total = sum((to_decimal(selector(row)) for row in daily), Decimal("0"))
        return decimal_round(total / Decimal(len(daily)), 2)

    @staticmethod
    def _coverage_ratio(logged_days: int, calendar_days: int) -> float | None:
        if calendar_days <= 0:
            return None
        ratio = decimal_round(Decimal(logged_days) / Decimal(calendar_days), 2)
        return float(ratio)
