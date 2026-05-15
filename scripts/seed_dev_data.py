"""開發環境假資料填充：支援日期區間、一年期飲食／訓練／體態，重複執行會 skip 已有紀錄的日期。"""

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
from app.shared.constants import MealType, RoleName
from app.utils.date_utils import TPE_TZ, UTC_TZ, to_tpe_datetime

MAX_SPAN_DAYS = 365
WORKOUT_WEEKDAYS = {0, 2, 4}  # 週一、週三、週五
DIET_LOG_COVERAGE = 0.75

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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="開發環境假資料填充 (Seeder)")
    parser.add_argument("--days", type=int, default=365, help="往回幾天（含今天），預設 365")
    parser.add_argument("--start-date", type=str, default=None, help="起始日期 YYYY-MM-DD（需與 --end-date 同時使用）")
    parser.add_argument("--end-date", type=str, default=None, help="結束日期 YYYY-MM-DD（需與 --start-date 同時使用）")
    parser.add_argument("--user-email", type=str, default=None, help="指定使用者 Email；未設則使用 Admin")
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


async def _fetch_existing_workout_dates(session: AsyncSession, user_id: int, start: date, end: date) -> set[date]:
    range_start, range_end = utc_range_for_tpe_dates(start, end)
    stmt = select(WorkoutSession.start_time).where(
        WorkoutSession.user_id == user_id,
        WorkoutSession.start_time >= range_start,
        WorkoutSession.start_time < range_end,
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {to_tpe_calendar_day(dt) for dt in rows}


async def seed_body_metrics(session: AsyncSession, user_id: int, start: date, end: date) -> tuple[int, int]:
    stmt = select(BodyMetricLog.record_date).where(
        BodyMetricLog.user_id == user_id,
        BodyMetricLog.record_date >= start,
        BodyMetricLog.record_date <= end,
    )
    existing_dates = set((await session.execute(stmt)).scalars().all())

    base_weight = 75.0
    base_fat = 20.0
    new_metrics: list[BodyMetricLog] = []
    skipped = 0

    for record_date in iter_dates(start, end):
        if record_date in existing_dates:
            skipped += 1
            continue

        day_index = (record_date - start).days
        weight = round(base_weight - (day_index * 0.03) + random.uniform(-0.4, 0.4), 1)  # noqa: S311
        body_fat = round(base_fat - (day_index * 0.015) + random.uniform(-0.2, 0.2), 1)  # noqa: S311

        new_metrics.append(
            BodyMetricLog(
                user_id=user_id,
                record_date=record_date,
                weight=weight,
                body_fat=body_fat,
                activity_level="moderate",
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


async def seed_diet_logs(
    session: AsyncSession,
    user_id: int,
    foods: list[FoodItem],
    start: date,
    end: date,
) -> tuple[int, int]:
    existing_dates = await _fetch_existing_diet_dates(session, user_id, start, end)

    diet_logs: list[DietLog] = []
    skipped = 0
    no_log_days = 0

    for record_day in iter_dates(start, end):
        if record_day in existing_dates:
            skipped += 1
            continue

        if not _should_seed_diet_for_day(record_day):
            no_log_days += 1
            continue

        meals: list[str] = [MealType.BREAKFAST, MealType.LUNCH, MealType.DINNER]
        if record_day.toordinal() % 10 < 3:
            meals.append(MealType.SNACK)

        daily_foods = random.choices(foods, k=len(meals))  # noqa: S311
        season_factor = 1.0 + 0.1 * ((record_day.month - 6) / 6)

        for meal_type, food in zip(meals, daily_foods, strict=True):
            hour = MEAL_HOURS[meal_type]
            record_at = tpe_day_to_utc(record_day, hour, random.randint(0, 45))  # noqa: S311
            serving_count = round(random.uniform(0.8, 2.2) * season_factor, 1)  # noqa: S311
            diet_logs.append(_build_diet_log(user_id, food, meal_type, record_at, serving_count))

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


async def seed_dummy_data(session: AsyncSession, user_id: int, start: date, end: date) -> None:
    span_days = (end - start).days + 1
    logger.info(f"📅 種子區間：{start.isoformat()} ~ {end.isoformat()}（{span_days} 曆日）")

    foods = await get_or_create_foods(session, user_id)
    exercises = await get_or_create_exercises(session, user_id)

    await seed_body_metrics(session, user_id, start, end)
    await seed_diet_logs(session, user_id, foods, start, end)
    await seed_workout_logs(session, user_id, exercises, start, end)

    logger.info("✅ 假資料處理階段完成 (等待 Commit)")


async def main() -> None:
    args = parse_args()
    start, end = resolve_date_range(args)

    logger.info("🚀 開始執行開發環境資料填充 (Seeder)...")
    async with AsyncSessionLocal() as session, transactional(session):
        user_id = await resolve_user_id(session, args.user_email)
        await seed_dummy_data(session, user_id, start, end)
    logger.info("🎉 Seeder 執行完畢！假資料已成功寫入資料庫。")


if __name__ == "__main__":
    asyncio.run(main())
