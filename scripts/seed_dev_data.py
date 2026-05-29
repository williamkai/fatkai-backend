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
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TypedDict

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import AsyncSessionLocal, transactional
from app.models import BodyMetricLog, DietLog, Exercise, FoodItem, WorkoutSession, WorkoutSet
from app.shared.constants import KCAL_PER_KG_FAT, ActivityLevel, BodyGoalType, Gender, MealType
from scripts.seed_lib import (
    MEAL_HOURS,
    InsightsProfileSeed,
    build_diet_log,
    calculate_age,
    compute_bmr_tdee,
    compute_target_calories,
    fetch_existing_diet_dates,
    food_by_name,
    get_or_create_foods,
    iter_dates,
    resolve_date_range,
    resolve_user_id,
    seed_user_profile,
    should_seed_diet_for_day,
    to_tpe_calendar_day,
    tpe_day_to_utc,
    utc_range_for_tpe_dates,
)

WORKOUT_WEEKDAYS = {0, 2, 4}  # 週一、週三、週五
DIET_LOG_COVERAGE = 0.75

# 固定餐次模板（食物名稱須存在於 FOODS_DATA）
MEAL_TEMPLATE: list[tuple[str, str, float]] = [
    (MealType.BREAKFAST, "燕麥片", 0.25),
    (MealType.LUNCH, "水煮雞胸肉", 0.22),
    (MealType.LUNCH, "白飯", 0.18),
    (MealType.DINNER, "煎鮭魚", 0.35),
]


class ExerciseDef(TypedDict):
    name: str
    part: str
    exercise_type: str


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

    def to_profile_seed(self) -> InsightsProfileSeed:
        return InsightsProfileSeed(
            gender=self.gender,
            birthday=self.birthday,
            goal_type=self.goal_type,
            calorie_offset=self.calorie_offset,
            target_weight_kg=self.target_weight_kg,
            height_cm=self.height_cm,
            activity_level=self.activity_level,
        )


CUT_SCENARIO = EnergyBalanceSeedConfig(
    start_weight_kg=75.0,
    end_weight_kg=72.5,
    start_body_fat_pct=20.0,
    end_body_fat_pct=17.0,
    height_cm=175.0,
    gender=Gender.MALE,
    birthday=date(1995, 6, 15),
    activity_level=ActivityLevel.MODERATE,
    goal_type=BodyGoalType.CUT,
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


def build_day_plan(start: date, end: date, config: EnergyBalanceSeedConfig) -> list[DayPlan]:
    """逐曆日產生體重軌跡與對齊 insights 的熱量計畫。"""
    days = list(iter_dates(start, end))
    if not days:
        return []

    span = len(days)
    weight_delta = config.end_weight_kg - config.start_weight_kg
    daily_balance = round((config.start_weight_kg - config.end_weight_kg) * KCAL_PER_KG_FAT / span, 2)

    plans: list[DayPlan] = []
    for index, record_date in enumerate(days):
        progress = index / (span - 1) if span > 1 else 0.0
        weight = round(config.start_weight_kg + weight_delta * progress, 2)
        fat_delta = config.end_body_fat_pct - config.start_body_fat_pct
        body_fat = round(config.start_body_fat_pct + fat_delta * progress, 1)

        age = calculate_age(config.birthday, record_date)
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
        log = build_diet_log(user_id, food, meal_type, record_at, serving_count)
        logs.append(log)
        logged_total = round(logged_total + log.logged_calories, 1)

    return logs


async def seed_diet_logs(
    session: AsyncSession,
    user_id: int,
    foods: list[FoodItem],
    day_plans: list[DayPlan],
    config: EnergyBalanceSeedConfig,
) -> tuple[int, int]:
    if not day_plans:
        return 0, 0

    start = day_plans[0].record_date
    end = day_plans[-1].record_date
    existing_dates = await fetch_existing_diet_dates(session, user_id, start, end)
    food_map = food_by_name(foods)

    diet_logs: list[DietLog] = []
    skipped = 0
    no_log_days = 0

    for plan in day_plans:
        if plan.record_date in existing_dates:
            skipped += 1
            continue

        if not should_seed_diet_for_day(plan.record_date, config.diet_coverage):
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

    await seed_user_profile(session, user_id, config.to_profile_seed())
    foods = await get_or_create_foods(session, user_id)
    exercises = await get_or_create_exercises(session, user_id)

    await seed_body_metrics(session, user_id, day_plans, config)
    await seed_diet_logs(session, user_id, foods, day_plans, config)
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
