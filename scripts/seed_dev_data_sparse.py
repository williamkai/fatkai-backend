"""開發環境稀疏假資料：體態每週／雙週一筆，最後體態早於查詢迄日，飲食簡化且覆蓋率較低。

用途：測試綜合分析「最後體態後推估區」（meta.days_after_last_body）、缺日 imputed、
TDEE 低信心等 UI，與 seed_dev_data.py（腳本 1）對照。

建議流程：
  1. 啟動 API（bootstrap 建立 Admin）
  2. uv run python scripts/seed_dev_data_sparse.py --days 90
     （若已跑過腳本 1，请加 --clear-range）

手動驗證：Analytics 綜合分析選「今年～今天」，觀察 days_after_last_body ≈ --tail-gap-days。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import argparse
import asyncio
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from loguru import logger
from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import AsyncSessionLocal, transactional
from app.models import BodyMetricLog, DietLog, FoodItem
from app.shared.constants import ActivityLevel, Gender, GoalType, MealType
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
    tpe_day_to_utc,
    utc_range_for_tpe_dates,
)

DEFAULT_BODY_INTERVAL = 7
DEFAULT_TAIL_GAP_DAYS = 14
DEFAULT_DIET_COVERAGE = 0.45

SPARSE_PROFILE = InsightsProfileSeed(
    gender=Gender.MALE,
    birthday=date(1995, 6, 15),
    goal_type=GoalType.CUT,
    calorie_offset=-400,
    target_weight_kg=72.0,
    height_cm=175.0,
    activity_level=ActivityLevel.MODERATE,
)

START_WEIGHT_KG = 75.0
END_WEIGHT_KG = 72.5
START_BODY_FAT_PCT = 20.0
END_BODY_FAT_PCT = 17.0

# 簡化飲食：早餐 + 午餐（各約一半當日熱量）
SPARSE_MEAL_PAIRS: list[tuple[str, str]] = [
    (MealType.BREAKFAST, "燕麥片"),
    (MealType.LUNCH, "水煮雞胸肉"),
]


@dataclass(frozen=True)
class BodySnapshot:
    record_date: date
    weight_kg: float
    body_fat_pct: float
    bmr: float
    tdee: float
    target_kcal: float


@dataclass(frozen=True)
class SparseSeedOptions:
    body_interval: int
    tail_gap_days: int
    diet_coverage: float
    clear_range: bool


@dataclass(frozen=True)
class DietSeedContext:
    start: date
    end: date
    target_by_date: dict[date, float]
    diet_coverage: float


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="開發環境稀疏假資料（綜合分析 UI 測試）")
    parser.add_argument("--days", type=int, default=90, help="往回幾天（含今天），預設 90")
    parser.add_argument("--start-date", type=str, default=None, help="起始日期 YYYY-MM-DD（需與 --end-date 同時使用）")
    parser.add_argument("--end-date", type=str, default=None, help="結束日期 YYYY-MM-DD（需與 --start-date 同時使用）")
    parser.add_argument("--user-email", type=str, default=None, help="指定使用者 Email；未設則使用 Admin")
    parser.add_argument(
        "--body-interval",
        type=int,
        default=DEFAULT_BODY_INTERVAL,
        help=f"體態紀錄間隔（曆日），預設 {DEFAULT_BODY_INTERVAL}",
    )
    parser.add_argument(
        "--tail-gap-days",
        type=int,
        default=DEFAULT_TAIL_GAP_DAYS,
        help=f"最後一筆體態距迄日的天數（推估區），預設 {DEFAULT_TAIL_GAP_DAYS}",
    )
    parser.add_argument(
        "--diet-coverage",
        type=float,
        default=DEFAULT_DIET_COVERAGE,
        help=f"飲食紀錄覆蓋率 0~1，預設 {DEFAULT_DIET_COVERAGE}",
    )
    parser.add_argument(
        "--clear-range",
        action="store_true",
        help="種子前刪除區間內既有體態與飲食紀錄（避免腳本 1 資料導致 skip）",
    )
    return parser.parse_args()


def _validate_sparse_args(args: argparse.Namespace) -> None:
    if args.body_interval < 1:
        raise ValueError("--body-interval 至少為 1")
    if args.tail_gap_days < 0:
        raise ValueError("--tail-gap-days 不可為負")
    if not 0.0 < args.diet_coverage <= 1.0:
        raise ValueError("--diet-coverage 須在 (0, 1] 之間")


def build_sparse_body_dates(
    start: date,
    end: date,
    body_interval: int,
    tail_gap_days: int,
) -> list[date]:
    """產生稀疏體態日期：自 start 起每隔 interval 天，且不晚於 end - tail_gap。"""
    last_allowed = end - timedelta(days=tail_gap_days)
    if last_allowed < start:
        return [start]

    dates: list[date] = []
    current = start
    while current <= last_allowed:
        dates.append(current)
        current += timedelta(days=body_interval)
    return dates


def build_body_snapshots(body_dates: list[date], profile: InsightsProfileSeed) -> list[BodySnapshot]:
    if not body_dates:
        return []

    span = len(body_dates)
    weight_delta = END_WEIGHT_KG - START_WEIGHT_KG
    fat_delta = END_BODY_FAT_PCT - START_BODY_FAT_PCT

    snapshots: list[BodySnapshot] = []
    for index, record_date in enumerate(body_dates):
        progress = index / (span - 1) if span > 1 else 0.0
        weight = round(START_WEIGHT_KG + weight_delta * progress, 2)
        body_fat = round(START_BODY_FAT_PCT + fat_delta * progress, 1)

        age = calculate_age(profile.birthday, record_date)
        bmr, tdee = compute_bmr_tdee(
            weight_kg=weight,
            height_cm=profile.height_cm,
            age=age,
            gender=profile.gender,
            activity_level=profile.activity_level,
        )
        target_kcal = compute_target_calories(
            tdee=tdee,
            calorie_offset=profile.calorie_offset,
            bmr=bmr,
        )
        snapshots.append(
            BodySnapshot(
                record_date=record_date,
                weight_kg=weight,
                body_fat_pct=body_fat,
                bmr=bmr,
                tdee=tdee,
                target_kcal=target_kcal,
            )
        )
    return snapshots


def build_target_by_date(snapshots: list[BodySnapshot], start: date, end: date) -> dict[date, float]:
    """LOCF：每日目標熱量沿用當日及以前最近一筆體態。"""
    if not snapshots:
        return {}

    result: dict[date, float] = {}
    idx = 0
    current_target: float | None = None
    for day in iter_dates(start, end):
        while idx < len(snapshots) and snapshots[idx].record_date <= day:
            current_target = snapshots[idx].target_kcal
            idx += 1
        if current_target is not None:
            result[day] = current_target
    return result


async def clear_insights_seed_range(
    session: AsyncSession,
    user_id: int,
    start: date,
    end: date,
) -> tuple[int, int]:
    body_result: CursorResult = await session.execute(  # type: ignore[assignment]
        delete(BodyMetricLog).where(
            BodyMetricLog.user_id == user_id,
            BodyMetricLog.record_date >= start,
            BodyMetricLog.record_date <= end,
        )
    )
    range_start, range_end = utc_range_for_tpe_dates(start, end)
    diet_result: CursorResult = await session.execute(  # type: ignore[assignment]
        delete(DietLog).where(
            DietLog.user_id == user_id,
            DietLog.record_at >= range_start,
            DietLog.record_at < range_end,
        )
    )
    body_deleted = int(body_result.rowcount or 0)
    diet_deleted = int(diet_result.rowcount or 0)
    logger.info(f"   ↳ 清除區間資料：體態 {body_deleted} 筆、飲食 {diet_deleted} 筆")
    return body_deleted, diet_deleted


async def seed_sparse_body_metrics(
    session: AsyncSession,
    user_id: int,
    snapshots: list[BodySnapshot],
    profile: InsightsProfileSeed,
) -> tuple[int, int]:
    if not snapshots:
        return 0, 0

    start = snapshots[0].record_date
    end = snapshots[-1].record_date
    stmt = select(BodyMetricLog.record_date).where(
        BodyMetricLog.user_id == user_id,
        BodyMetricLog.record_date >= start,
        BodyMetricLog.record_date <= end,
    )
    existing_dates = set((await session.execute(stmt)).scalars().all())

    new_metrics: list[BodyMetricLog] = []
    skipped = 0
    for snap in snapshots:
        if snap.record_date in existing_dates:
            skipped += 1
            continue
        new_metrics.append(
            BodyMetricLog(
                user_id=user_id,
                record_date=snap.record_date,
                weight=snap.weight_kg,
                height=profile.height_cm,
                body_fat=snap.body_fat_pct,
                activity_level=profile.activity_level,
                bmr=snap.bmr,
                tdee=snap.tdee,
                calorie_offset=profile.calorie_offset,
                goal_type=profile.goal_type,
                target_calories=snap.target_kcal,
                client_uuid=str(uuid.uuid4()),
            )
        )

    if new_metrics:
        session.add_all(new_metrics)

    last_body = snapshots[-1].record_date
    logger.info(f"   ↳ 稀疏體態：新增 {len(new_metrics)} 筆，skip {skipped} 筆；最後體態日 {last_body.isoformat()}")
    return len(new_metrics), skipped


def _kcal_offset_for_day(record_day: date) -> float:
    """deterministic 當日攝取偏移（約 ±12%）。"""
    bucket = (record_day.toordinal() * 17) % 25
    return 0.88 + bucket * 0.01


def _build_sparse_diet_logs_for_day(
    user_id: int,
    record_day: date,
    target_kcal: float,
    food_map: dict[str, FoodItem],
) -> list[DietLog]:
    daily_kcal = round(target_kcal * _kcal_offset_for_day(record_day), 1)
    per_meal = round(daily_kcal / len(SPARSE_MEAL_PAIRS), 1)
    logs: list[DietLog] = []
    logged_total = 0.0

    for index, (meal_type, food_name) in enumerate(SPARSE_MEAL_PAIRS):
        food = food_map.get(food_name)
        if food is None or food.calories <= 0:
            msg = f"簡化飲食食物不存在或熱量為 0：{food_name}"
            raise ValueError(msg)

        is_last = index == len(SPARSE_MEAL_PAIRS) - 1
        meal_kcal = round(daily_kcal - logged_total, 1) if is_last else per_meal
        serving_count = round(meal_kcal / food.calories, 2)
        minute = (record_day.toordinal() + index * 11) % 46
        record_at = tpe_day_to_utc(record_day, MEAL_HOURS[meal_type], minute)
        log = build_diet_log(user_id, food, meal_type, record_at, serving_count)
        logs.append(log)
        logged_total = round(logged_total + log.logged_calories, 1)

    return logs


async def seed_sparse_diet_logs(
    session: AsyncSession,
    user_id: int,
    foods: list[FoodItem],
    ctx: DietSeedContext,
) -> tuple[int, int, int]:
    existing_dates = await fetch_existing_diet_dates(session, user_id, ctx.start, ctx.end)
    food_map = food_by_name(foods)

    diet_logs: list[DietLog] = []
    skipped = 0
    no_log_days = 0
    no_target_days = 0

    for record_day in iter_dates(ctx.start, ctx.end):
        if record_day in existing_dates:
            skipped += 1
            continue

        target_kcal = ctx.target_by_date.get(record_day)
        if target_kcal is None:
            no_target_days += 1
            continue

        if not should_seed_diet_for_day(record_day, ctx.diet_coverage):
            no_log_days += 1
            continue

        diet_logs.extend(_build_sparse_diet_logs_for_day(user_id, record_day, target_kcal, food_map))

    if diet_logs:
        session.add_all(diet_logs)

    logger.info(
        f"   ↳ 稀疏飲食：新增 {len(diet_logs)} 筆，skip 已有紀錄 {skipped} 天，"
        f"未記錄日 {no_log_days} 天，尚無體態目標 {no_target_days} 天"
    )
    return len(diet_logs), skipped, no_log_days


async def seed_sparse_data(
    session: AsyncSession,
    user_id: int,
    start: date,
    end: date,
    options: SparseSeedOptions,
) -> None:
    span_days = (end - start).days + 1
    profile = SPARSE_PROFILE

    if options.clear_range:
        await clear_insights_seed_range(session, user_id, start, end)

    body_dates = build_sparse_body_dates(start, end, options.body_interval, options.tail_gap_days)
    snapshots = build_body_snapshots(body_dates, profile)
    target_by_date = build_target_by_date(snapshots, start, end)

    last_body = snapshots[-1].record_date if snapshots else None
    projected_tail = (end - last_body).days if last_body else 0

    logger.info(f"📅 稀疏種子區間：{start.isoformat()} ~ {end.isoformat()}（{span_days} 曆日）")
    logger.info(
        f"   ↳ 體態間隔 {options.body_interval} 天、尾端缺口 {options.tail_gap_days} 天、"
        f"預計體態 {len(snapshots)} 筆、最後體態後推估約 {projected_tail} 天"
    )
    logger.info(f"   ↳ 飲食覆蓋率目標 {options.diet_coverage:.0%}")

    await seed_user_profile(session, user_id, profile)
    foods = await get_or_create_foods(session, user_id)

    await seed_sparse_body_metrics(session, user_id, snapshots, profile)
    await seed_sparse_diet_logs(
        session,
        user_id,
        foods,
        DietSeedContext(
            start=start,
            end=end,
            target_by_date=target_by_date,
            diet_coverage=options.diet_coverage,
        ),
    )

    logger.info("✅ 稀疏假資料處理階段完成 (等待 Commit)")


async def main() -> None:
    args = parse_args()
    _validate_sparse_args(args)
    start, end = resolve_date_range(args)

    logger.info("🚀 開始執行稀疏假資料填充 (Sparse Seeder)...")
    async with AsyncSessionLocal() as session, transactional(session):
        user_id = await resolve_user_id(session, args.user_email)
        await seed_sparse_data(
            session,
            user_id,
            start,
            end,
            SparseSeedOptions(
                body_interval=args.body_interval,
                tail_gap_days=args.tail_gap_days,
                diet_coverage=args.diet_coverage,
                clear_range=args.clear_range,
            ),
        )
    logger.info("🎉 稀疏 Seeder 執行完畢！可在綜合分析頁驗證推估區與缺日補值。")


if __name__ == "__main__":
    asyncio.run(main())
