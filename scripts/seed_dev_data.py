"""開發環境假資料填充：支援日期區間、飲食／訓練／體態，重複執行會 skip 已有紀錄的日期。

能量平衡（--scenario cut，預設）會對齊 insights 公式：
  balance = consumed - target；projected = start - cum_balance / 7700

建議流程（清空 DB 後）：
  1. 啟動 API（bootstrap 建立 Admin）
  2. uv run python scripts/seed_dev_data.py --days 90
"""

from __future__ import annotations

import sys
from pathlib import Path

# 允許直接執行：uv run python scripts/seed_dev_data.py
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import argparse
import asyncio
import random
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TypedDict

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import AsyncSessionLocal, transactional
from app.features.user.repositories import UserProfileRepository
from app.models import (
    BodyMetricLog,
    DietLog,
    Exercise,
    FoodItem,
    User,
    UserRole,
    WorkoutSession,
    WorkoutSet,
)
from app.shared.constants import (
    ACTIVITY_MULTIPLIERS,
    KCAL_PER_KG_FAT,
    ActivityLevel,
    Gender,
    GoalType,
    MealType,
    RoleName,
)
from app.utils.date_utils import TPE_TZ, UTC_TZ, to_tpe_datetime

MAX_SPAN_DAYS = 365
WORKOUT_WEEKDAYS = {0, 2, 4}  # 週一、週三、週五
DIET_LOG_COVERAGE = 0.75

# 固定餐次模板（食物名稱須存在於 FOODS_DATA）
MEAL_TEMPLATE: list[tuple[str, str, float]] = [
    (MealType.BREAKFAST, "燕麥片", 0.25),
    (MealType.LUNCH, "水煮雞胸肉", 0.22),
    (MealType.LUNCH, "白飯", 0.18),
    (MealType.DINNER, "煎鮭魚", 0.35),
]

MEAL_HOURS: dict[str, int] = {
    MealType.BREAKFAST: 8,
    MealType.LUNCH: 12,
    MealType.DINNER: 18,
    MealType.SNACK: 15,
}


class FoodDef(TypedDict, total=False):
    name: str
    brand: str | None
    calories: float
    protein: float
    fat: float
    carbohydrates: float
    serving_amount: float
    serving_unit: str


class ExerciseDef(TypedDict):
    name: str
    part: str
    exercise_type: str


FOODS_DATA: list[FoodDef] = [
    {"name": "水煮雞胸肉", "brand": "大成", "calories": 104, "protein": 23.0, "fat": 1.5, "carbohydrates": 0.0},
    {"name": "烤地瓜", "brand": "瓜瓜園", "calories": 114, "protein": 1.2, "fat": 0.2, "carbohydrates": 25.0},
    {
        "name": "無糖豆漿",
        "brand": "義美",
        "calories": 35,
        "protein": 3.2,
        "fat": 1.4,
        "carbohydrates": 1.1,
        "serving_unit": "ml",
    },
    {"name": "白飯", "brand": "台梗九號", "calories": 130, "protein": 2.5, "fat": 0.3, "carbohydrates": 28.0},
    {"name": "煎鮭魚", "brand": None, "calories": 206, "protein": 22.0, "fat": 12.0, "carbohydrates": 0.0},
    {"name": "燕麥片", "brand": "桂格", "calories": 68, "protein": 2.4, "fat": 1.4, "carbohydrates": 12.0},
    {"name": "香蕉", "brand": None, "calories": 89, "protein": 1.1, "fat": 0.3, "carbohydrates": 23.0},
    {"name": "希臘優格", "brand": "福樂", "calories": 59, "protein": 10.0, "fat": 0.4, "carbohydrates": 3.6},
    {
        "name": "綜合堅果",
        "brand": "每日坚果",
        "calories": 607,
        "protein": 15.0,
        "fat": 54.0,
        "carbohydrates": 18.0,
        "serving_amount": 30.0,
    },
    {"name": "蔬菜沙拉", "brand": None, "calories": 25, "protein": 1.5, "fat": 0.2, "carbohydrates": 5.0},
]

EXERCISES_DATA: list[ExerciseDef] = [
    {"name": "槓鈴臥推", "part": "胸部", "exercise_type": "槓鈴"},
    {"name": "啞鈴飛鳥", "part": "胸部", "exercise_type": "啞鈴"},
    {"name": "滑輪下拉", "part": "背部", "exercise_type": "機械"},
    {"name": "槓鈴划船", "part": "背部", "exercise_type": "槓鈴"},
    {"name": "槓鈴深蹲", "part": "腿部", "exercise_type": "槓鈴"},
    {"name": "羅馬尼亞硬舉", "part": "腿部", "exercise_type": "槓鈴"},
    {"name": "腿推", "part": "腿部", "exercise_type": "機械"},
    {"name": "肩推", "part": "肩部", "exercise_type": "槓鈴"},
    {"name": "側平舉", "part": "肩部", "exercise_type": "啞鈴"},
    {"name": "二頭彎舉", "part": "手臂", "exercise_type": "啞鈴"},
    {"name": "三頭下壓", "part": "手臂", "exercise_type": "機械"},
]

EXERCISE_BASE_WEIGHTS: dict[str, float] = {
    "槓鈴臥推": 50.0,
    "啞鈴飛鳥": 14.0,
    "滑輪下拉": 45.0,
    "槓鈴划船": 55.0,
    "槓鈴深蹲": 70.0,
    "羅馬尼亞硬舉": 60.0,
    "腿推": 100.0,
    "肩推": 35.0,
    "側平舉": 8.0,
    "二頭彎舉": 12.0,
    "三頭下壓": 25.0,
}


@dataclass(frozen=True)
class WorkoutDayTemplate:
    title: str
    parts: tuple[str, ...]


WORKOUT_TEMPLATES: list[WorkoutDayTemplate] = [
    WorkoutDayTemplate("推胸日", ("胸部", "肩部", "手臂")),
    WorkoutDayTemplate("拉背日", ("背部", "手臂")),
    WorkoutDayTemplate("練腿日", ("腿部",)),
    WorkoutDayTemplate("肩臂日", ("肩部", "手臂")),
]


@dataclass(frozen=True)
class EnergyBalanceSeedConfig:
    """能量平衡假資料劇本（與 insights 公式對齊）。"""

    start_weight_kg: float
    end_weight_kg: float
    start_body_fat_pct: float
    end_body_fat_pct: float
    height_cm: float
    gender: str
    birthday: date
    activity_level: str
    goal_type: str
    calorie_offset: int
    target_weight_kg: float
    diet_coverage: float = DIET_LOG_COVERAGE


CUT_SCENARIO = EnergyBalanceSeedConfig(
    start_weight_kg=75.0,
    end_weight_kg=72.5,
    start_body_fat_pct=20.0,
    end_body_fat_pct=17.0,
    height_cm=175.0,
    gender=Gender.MALE,
    birthday=date(1995, 6, 15),
    activity_level=ActivityLevel.MODERATE,
    goal_type=GoalType.CUT,
    calorie_offset=-400,
    target_weight_kg=72.0,
)


@dataclass(frozen=True)
class DayPlan:
    """單日體態／熱量計畫。"""

    record_date: date
    weight_kg: float
    body_fat_pct: float
    bmr: float
    tdee: float
    target_kcal: float
    planned_balance_kcal: float
    planned_consumed_kcal: float


def _scenario_config(scenario: str) -> EnergyBalanceSeedConfig:
    if scenario == "cut":
        return CUT_SCENARIO
    msg = f"不支援的 scenario: {scenario}（目前僅 cut）"
    raise ValueError(msg)


def _calculate_age(birthday: date, on_date: date) -> int:
    return on_date.year - birthday.year - ((on_date.month, on_date.day) < (birthday.month, birthday.day))


def compute_bmr_tdee(
    *,
    weight_kg: float,
    height_cm: float,
    age: int,
    gender: str,
    activity_level: str,
) -> tuple[float, float]:
    """鏡像 BodyMetricService._calculate_tdee。"""
    if gender.upper() == Gender.MALE:
        bmr = (10 * weight_kg) + (6.25 * height_cm) - (5 * age) + 5
    else:
        bmr = (10 * weight_kg) + (6.25 * height_cm) - (5 * age) - 161

    try:
        multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel(activity_level)]
    except ValueError:
        multiplier = ACTIVITY_MULTIPLIERS[ActivityLevel.SEDENTARY]

    bmr_rounded = round(bmr, 2)
    tdee = round(bmr_rounded * multiplier, 2)
    return bmr_rounded, tdee


def compute_target_calories(*, tdee: float, calorie_offset: int, bmr: float) -> float:
    return round(max(tdee + calorie_offset, bmr), 2)


def build_day_plan(start: date, end: date, config: EnergyBalanceSeedConfig) -> list[DayPlan]:
    """逐曆日產生體重軌跡與對齊 insights 的熱量計畫。"""
    days = list(iter_dates(start, end))
    if not days:
        return []

    span = len(days)
    weight_delta = config.end_weight_kg - config.start_weight_kg
    # projected_end = start - cum_balance/7700 → 常數日均 balance
    daily_balance = round((config.start_weight_kg - config.end_weight_kg) * KCAL_PER_KG_FAT / span, 2)

    plans: list[DayPlan] = []
    for index, record_date in enumerate(days):
        progress = index / (span - 1) if span > 1 else 0.0
        weight = round(config.start_weight_kg + weight_delta * progress, 2)
        fat_delta = config.end_body_fat_pct - config.start_body_fat_pct
        body_fat = round(config.start_body_fat_pct + fat_delta * progress, 1)

        age = _calculate_age(config.birthday, record_date)
        bmr, tdee = compute_bmr_tdee(
            weight_kg=weight,
            height_cm=config.height_cm,
            age=age,
            gender=config.gender,
            activity_level=config.activity_level,
        )
        target_kcal = compute_target_calories(
            tdee=tdee,
            calorie_offset=config.calorie_offset,
            bmr=bmr,
        )
        planned_consumed = round(target_kcal + daily_balance, 2)

        plans.append(
            DayPlan(
                record_date=record_date,
                weight_kg=weight,
                body_fat_pct=body_fat,
                bmr=bmr,
                tdee=tdee,
                target_kcal=target_kcal,
                planned_balance_kcal=daily_balance,
                planned_consumed_kcal=planned_consumed,
            )
        )

    return plans


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="開發環境假資料填充 (Seeder)")
    parser.add_argument("--days", type=int, default=365, help="往回幾天（含今天），預設 365")
    parser.add_argument("--start-date", type=str, default=None, help="起始日期 YYYY-MM-DD（需與 --end-date 同時使用）")
    parser.add_argument("--end-date", type=str, default=None, help="結束日期 YYYY-MM-DD（需與 --start-date 同時使用）")
    parser.add_argument("--user-email", type=str, default=None, help="指定使用者 Email；未設則使用 Admin")
    parser.add_argument(
        "--scenario",
        type=str,
        default="cut",
        choices=["cut"],
        help="能量平衡假資料劇本（預設 cut：體重與熱量對齊 insights）",
    )
    return parser.parse_args()


def resolve_date_range(args: argparse.Namespace) -> tuple[date, date]:
    has_start = args.start_date is not None
    has_end = args.end_date is not None
    if has_start != has_end:
        msg = "--start-date 與 --end-date 需同時指定，或皆省略以使用 --days"
        raise ValueError(msg)

    if has_start and has_end:
        start = date.fromisoformat(args.start_date)
        end = date.fromisoformat(args.end_date)
    else:
        end = date.today()
        start = end - timedelta(days=args.days - 1)

    if end < start:
        raise ValueError("end_date 不可早於 start_date")

    span_days = (end - start).days + 1
    if span_days > MAX_SPAN_DAYS:
        raise ValueError(f"查詢區間不可超過 {MAX_SPAN_DAYS} 個曆日（目前 {span_days} 天）")

    return start, end


def iter_dates(start: date, end: date) -> Iterator[date]:
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def tpe_day_to_utc(record_day: date, hour: int, minute: int = 0) -> datetime:
    local_dt = datetime.combine(record_day, time(hour, minute), tzinfo=TPE_TZ)
    return local_dt.astimezone(UTC_TZ)


def utc_range_for_tpe_dates(start: date, end: date) -> tuple[datetime, datetime]:
    range_start = tpe_day_to_utc(start, 0, 0)
    range_end = tpe_day_to_utc(end, 23, 59) + timedelta(minutes=1)
    return range_start, range_end


def to_tpe_calendar_day(dt: datetime) -> date:
    return to_tpe_datetime(dt).date()  # type: ignore


def _should_seed_diet_for_day(record_day: date) -> bool:
    """依曆日決定是否產生飲食（約 75% 覆蓋率，重跑結果一致）。"""
    bucket = (record_day.toordinal() * 31) % 100
    return bucket < int(DIET_LOG_COVERAGE * 100)


async def resolve_user_id(session: AsyncSession, email: str | None) -> int:
    if email:
        stmt = select(User).where(User.email == email).limit(1)
        result = await session.execute(stmt)
        user = result.scalars().first()
        if not user:
            raise RuntimeError(f"❌ 找不到 Email 為 {email} 的使用者。")
        logger.info(f"✅ 找到使用者 (ID: {user.id}, Email: {user.email})")
        return user.id

    stmt = select(User).join(UserRole).where(UserRole.name == RoleName.ADMIN).order_by(User.id.asc()).limit(1)
    result = await session.execute(stmt)
    admin_user = result.scalars().first()
    if not admin_user:
        raise RuntimeError("❌ 找不到 Admin 帳號，請先確認已執行過 app.core.bootstrap 的系統初始化。")
    logger.info(f"✅ 找到 Admin 帳號 (ID: {admin_user.id}, Email: {admin_user.email})")
    return admin_user.id


def _brand_condition(brand: str | None):
    if brand is None:
        return FoodItem.brand.is_(None)
    return FoodItem.brand == brand


async def _get_or_create_food_branch(session: AsyncSession, user_id: int, food_def: FoodDef) -> FoodItem:
    name = food_def["name"]  # type: ignore
    brand = food_def.get("brand")

    branch_stmt = select(FoodItem).where(
        FoodItem.creator_id == user_id,
        FoodItem.name == name,
        _brand_condition(brand),
        FoodItem.parent_id.isnot(None),
    )
    branch = (await session.execute(branch_stmt)).scalars().first()
    if branch:
        return branch

    root_stmt = select(FoodItem).where(
        FoodItem.is_public.is_(True),
        FoodItem.creator_id.is_(None),
        FoodItem.name == name,
        _brand_condition(brand),
    )
    root = (await session.execute(root_stmt)).scalars().first()
    if not root:
        root = FoodItem(
            name=name,
            brand=brand,
            serving_amount=food_def.get("serving_amount", 100.0),
            serving_unit=food_def.get("serving_unit", "g"),
            calories=food_def["calories"],  # type: ignore
            protein=food_def["protein"],  # type: ignore
            fat=food_def["fat"],  # type: ignore
            carbohydrates=food_def["carbohydrates"],  # type: ignore
            is_public=True,
            creator_id=None,
        )
        session.add(root)
        await session.flush()

    branch = FoodItem(
        name=root.name,
        brand=root.brand,
        serving_amount=root.serving_amount,
        serving_unit=root.serving_unit,
        calories=root.calories,
        protein=root.protein,
        fat=root.fat,
        carbohydrates=root.carbohydrates,
        is_public=False,
        creator_id=user_id,
        parent_id=root.id,
    )
    session.add(branch)
    await session.flush()
    return branch


async def get_or_create_foods(session: AsyncSession, user_id: int) -> list[FoodItem]:
    branches: list[FoodItem] = []
    for food_def in FOODS_DATA:
        branches.append(await _get_or_create_food_branch(session, user_id, food_def))
    logger.info(f"   ↳ 食物分支就緒：{len(branches)} 筆")
    return branches


async def _get_or_create_exercise_branch(session: AsyncSession, user_id: int, ex_def: ExerciseDef) -> Exercise:
    name = ex_def["name"]
    part = ex_def["part"]
    exercise_type = ex_def["exercise_type"]

    branch_stmt = select(Exercise).where(
        Exercise.creator_id == user_id,
        Exercise.name == name,
        Exercise.part == part,
        Exercise.exercise_type == exercise_type,
        Exercise.deleted_at.is_(None),
        Exercise.parent_id.isnot(None),
    )
    branch = (await session.execute(branch_stmt)).scalars().first()
    if branch:
        return branch

    root_stmt = select(Exercise).where(
        Exercise.is_public.is_(True),
        Exercise.creator_id.is_(None),
        Exercise.name == name,
        Exercise.part == part,
        Exercise.exercise_type == exercise_type,
        Exercise.deleted_at.is_(None),
    )
    root = (await session.execute(root_stmt)).scalars().first()
    if not root:
        root = Exercise(**ex_def, is_public=True, creator_id=None)
        session.add(root)
        await session.flush()

    branch = Exercise(
        name=root.name,
        part=root.part,
        exercise_type=root.exercise_type,
        is_public=False,
        creator_id=user_id,
        parent_id=root.id,
    )
    session.add(branch)
    await session.flush()
    return branch


async def get_or_create_exercises(session: AsyncSession, user_id: int) -> list[Exercise]:
    branches: list[Exercise] = []
    for ex_def in EXERCISES_DATA:
        branches.append(await _get_or_create_exercise_branch(session, user_id, ex_def))
    logger.info(f"   ↳ 動作分支就緒：{len(branches)} 筆")
    return branches


async def _fetch_existing_diet_dates(session: AsyncSession, user_id: int, start: date, end: date) -> set[date]:
    range_start, range_end = utc_range_for_tpe_dates(start, end)
    stmt = select(DietLog.record_at).where(
        DietLog.user_id == user_id,
        DietLog.record_at >= range_start,
        DietLog.record_at < range_end,
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {to_tpe_calendar_day(dt) for dt in rows}


async def seed_user_profile_for_insights(
    session: AsyncSession,
    user_id: int,
    config: EnergyBalanceSeedConfig,
) -> None:
    """確保 profile 具備 TDEE 與 insights 目標欄位（每次執行皆更新）。"""
    repo = UserProfileRepository(session)
    await repo.upsert(
        user_id,
        {
            "gender": config.gender,
            "birthday": config.birthday,
            "goal_type": config.goal_type,
            "calorie_offset": config.calorie_offset,
            "target_weight_kg": config.target_weight_kg,
        },
    )
    logger.info(
        f"   ↳ 使用者 profile：goal={config.goal_type}, offset={config.calorie_offset}, "
        f"target_weight={config.target_weight_kg} kg"
    )


async def _fetch_existing_workout_dates(session: AsyncSession, user_id: int, start: date, end: date) -> set[date]:
    range_start, range_end = utc_range_for_tpe_dates(start, end)
    stmt = select(WorkoutSession.start_time).where(
        WorkoutSession.user_id == user_id,
        WorkoutSession.start_time >= range_start,
        WorkoutSession.start_time < range_end,
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {to_tpe_calendar_day(dt) for dt in rows}


async def seed_body_metrics(
    session: AsyncSession,
    user_id: int,
    day_plans: list[DayPlan],
    config: EnergyBalanceSeedConfig,
) -> tuple[int, int]:
    if not day_plans:
        return 0, 0

    start = day_plans[0].record_date
    end = day_plans[-1].record_date
    stmt = select(BodyMetricLog.record_date).where(
        BodyMetricLog.user_id == user_id,
        BodyMetricLog.record_date >= start,
        BodyMetricLog.record_date <= end,
    )
    existing_dates = set((await session.execute(stmt)).scalars().all())

    new_metrics: list[BodyMetricLog] = []
    skipped = 0

    for plan in day_plans:
        if plan.record_date in existing_dates:
            skipped += 1
            continue

        new_metrics.append(
            BodyMetricLog(
                user_id=user_id,
                record_date=plan.record_date,
                weight=plan.weight_kg,
                height=config.height_cm,
                body_fat=plan.body_fat_pct,
                activity_level=config.activity_level,
                bmr=plan.bmr,
                tdee=plan.tdee,
                calorie_offset=config.calorie_offset,
                goal_type=config.goal_type,
                target_calories=plan.target_kcal,
                client_uuid=str(uuid.uuid4()),
            )
        )

    if new_metrics:
        session.add_all(new_metrics)

    logger.info(f"   ↳ 身體數據：新增 {len(new_metrics)} 筆，skip {skipped} 天")
    return len(new_metrics), skipped


def _build_diet_log(
    user_id: int,
    food: FoodItem,
    meal_type: str,
    record_at: datetime,
    serving_count: float,
) -> DietLog:
    return DietLog(
        user_id=user_id,
        food_item_id=food.id,
        meal_type=meal_type,
        record_at=record_at,
        serving_count=serving_count,
        snapshot_food_name=food.name,
        snapshot_brand=food.brand,
        snapshot_unit=food.serving_unit,
        logged_calories=round(food.calories * serving_count, 1),
        logged_protein=round(food.protein * serving_count, 1),
        logged_fat=round(food.fat * serving_count, 1),
        logged_carbs=round(food.carbohydrates * serving_count, 1),
        logged_sodium=0.0,
        client_uuid=str(uuid.uuid4()),
    )


def _food_by_name(foods: list[FoodItem]) -> dict[str, FoodItem]:
    return {food.name: food for food in foods}


def _build_coherent_diet_logs_for_day(
    user_id: int,
    plan: DayPlan,
    food_map: dict[str, FoodItem],
) -> list[DietLog]:
    """依固定餐次模板拆分當日攝取，最後一筆吃掉四捨五入誤差。"""
    logs: list[DietLog] = []
    logged_total = 0.0
    template = MEAL_TEMPLATE

    for index, (meal_type, food_name, ratio) in enumerate(template):
        food = food_map.get(food_name)
        if food is None or food.calories <= 0:
            msg = f"餐次模板食物不存在或熱量為 0：{food_name}"
            raise ValueError(msg)

        is_last = index == len(template) - 1
        if is_last:
            meal_kcal = round(plan.planned_consumed_kcal - logged_total, 1)
        else:
            meal_kcal = round(plan.planned_consumed_kcal * ratio, 1)

        serving_count = round(meal_kcal / food.calories, 2)
        minute = (plan.record_date.toordinal() + index * 7) % 46
        record_at = tpe_day_to_utc(plan.record_date, MEAL_HOURS[meal_type], minute)
        log = _build_diet_log(user_id, food, meal_type, record_at, serving_count)
        logs.append(log)
        logged_total = round(logged_total + log.logged_calories, 1)

    return logs


async def seed_diet_logs(
    session: AsyncSession,
    user_id: int,
    foods: list[FoodItem],
    day_plans: list[DayPlan],
) -> tuple[int, int]:
    if not day_plans:
        return 0, 0

    start = day_plans[0].record_date
    end = day_plans[-1].record_date
    existing_dates = await _fetch_existing_diet_dates(session, user_id, start, end)
    food_map = _food_by_name(foods)

    diet_logs: list[DietLog] = []
    skipped = 0
    no_log_days = 0

    for plan in day_plans:
        if plan.record_date in existing_dates:
            skipped += 1
            continue

        if not _should_seed_diet_for_day(plan.record_date):
            no_log_days += 1
            continue

        diet_logs.extend(_build_coherent_diet_logs_for_day(user_id, plan, food_map))

    if diet_logs:
        session.add_all(diet_logs)

    logger.info(f"   ↳ 飲食紀錄：新增 {len(diet_logs)} 筆，skip 已有紀錄 {skipped} 天，未記錄日 {no_log_days} 天")
    return len(diet_logs), skipped


def _exercises_for_template(exercises: list[Exercise], template: WorkoutDayTemplate) -> list[Exercise]:
    pool = [ex for ex in exercises if ex.part in template.parts]
    if not pool:
        pool = exercises
    count = min(len(pool), random.randint(3, 5))  # noqa: S311
    return random.sample(pool, k=count)


def _progressive_weight(exercise_name: str, weeks_elapsed: int) -> float:
    base = EXERCISE_BASE_WEIGHTS.get(exercise_name, 40.0)
    return round(base + weeks_elapsed * 2.5 + random.uniform(-1.5, 1.5), 1)  # noqa: S311


async def seed_workout_logs(
    session: AsyncSession,
    user_id: int,
    exercises: list[Exercise],
    start: date,
    end: date,
) -> tuple[int, int, int]:
    existing_dates = await _fetch_existing_workout_dates(session, user_id, start, end)

    sessions: list[WorkoutSession] = []
    session_meta: list[tuple[WorkoutSession, WorkoutDayTemplate, date]] = []
    skipped = 0
    template_index = 0

    for record_day in iter_dates(start, end):
        if record_day.weekday() not in WORKOUT_WEEKDAYS:
            continue
        if record_day in existing_dates:
            skipped += 1
            continue

        template = WORKOUT_TEMPLATES[template_index % len(WORKOUT_TEMPLATES)]
        template_index += 1

        start_time = tpe_day_to_utc(record_day, random.randint(18, 20), random.randint(0, 30))  # noqa: S311
        end_time = start_time + timedelta(hours=1)

        session_obj = WorkoutSession(
            user_id=user_id,
            title=template.title,
            start_time=start_time,
            end_time=end_time,
            note="開發環境自動產生",
            client_uuid=str(uuid.uuid4()),
        )
        sessions.append(session_obj)
        session_meta.append((session_obj, template, record_day))

    if sessions:
        session.add_all(sessions)
        await session.flush()

    sets: list[WorkoutSet] = []
    for session_obj, template, record_day in session_meta:
        chosen = _exercises_for_template(exercises, template)
        weeks_elapsed = (record_day - start).days // 7
        set_order = 1
        for ex in chosen:
            num_sets = random.randint(3, 4)  # noqa: S311
            weight = _progressive_weight(ex.name, weeks_elapsed)
            for _ in range(num_sets):
                sets.append(
                    WorkoutSet(
                        session_id=session_obj.id,
                        exercise_id=ex.id,
                        set_order=set_order,
                        weight=weight,
                        reps=random.randint(8, 12),  # noqa: S311
                        rpe=round(random.uniform(7.0, 9.0), 1),  # noqa: S311
                        rest_seconds=random.choice([60, 90, 120]),  # noqa: S311
                        client_uuid=str(uuid.uuid4()),
                    )
                )
                set_order += 1

    if sets:
        session.add_all(sets)

    logger.info(f"   ↳ 訓練紀錄：新增 {len(sessions)} 場、{len(sets)} 組，skip 已有紀錄 {skipped} 天")
    return len(sessions), len(sets), skipped


async def seed_dummy_data(
    session: AsyncSession,
    user_id: int,
    start: date,
    end: date,
    scenario: str,
) -> None:
    span_days = (end - start).days + 1
    config = _scenario_config(scenario)
    day_plans = build_day_plan(start, end, config)

    logger.info(f"📅 種子區間：{start.isoformat()} ~ {end.isoformat()}（{span_days} 曆日，scenario={scenario}）")
    if day_plans:
        first, last = day_plans[0], day_plans[-1]
        logger.info(
            f"   ↳ 能量平衡劇本：體重 {first.weight_kg}→{last.weight_kg} kg，"
            f"日均 balance≈{first.planned_balance_kcal} kcal"
        )

    await seed_user_profile_for_insights(session, user_id, config)
    foods = await get_or_create_foods(session, user_id)
    exercises = await get_or_create_exercises(session, user_id)

    await seed_body_metrics(session, user_id, day_plans, config)
    await seed_diet_logs(session, user_id, foods, day_plans)
    await seed_workout_logs(session, user_id, exercises, start, end)

    logger.info("✅ 假資料處理階段完成 (等待 Commit)")


async def main() -> None:
    args = parse_args()
    start, end = resolve_date_range(args)

    logger.info("🚀 開始執行開發環境資料填充 (Seeder)...")
    async with AsyncSessionLocal() as session, transactional(session):
        user_id = await resolve_user_id(session, args.user_email)
        await seed_dummy_data(session, user_id, start, end, args.scenario)
    logger.info("🎉 Seeder 執行完畢！假資料已成功寫入資料庫。")


if __name__ == "__main__":
    asyncio.run(main())
