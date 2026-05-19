"""開發環境種子腳本共用工具（seed_dev_data / seed_dev_data_sparse）。"""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TypedDict

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.user.repositories import UserProfileRepository
from app.models import DietLog, FoodItem, User, UserRole
from app.shared.constants import ACTIVITY_MULTIPLIERS, ActivityLevel, Gender, MealType, RoleName
from app.utils.date_utils import TPE_TZ, UTC_TZ, to_tpe_datetime

MAX_SPAN_DAYS = 365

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


@dataclass(frozen=True)
class InsightsProfileSeed:
    """insights 所需的使用者 profile 與體態快照欄位。"""

    gender: str
    birthday: date
    goal_type: str
    calorie_offset: int
    target_weight_kg: float
    height_cm: float
    activity_level: str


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
    return to_tpe_datetime(dt).date()  # type: ignore[return-value]


def should_seed_diet_for_day(record_day: date, coverage: float) -> bool:
    """依曆日決定是否產生飲食（deterministic，重跑結果一致）。"""
    bucket = (record_day.toordinal() * 31) % 100
    return bucket < int(coverage * 100)


def calculate_age(birthday: date, on_date: date) -> int:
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


async def seed_user_profile(session: AsyncSession, user_id: int, profile: InsightsProfileSeed) -> None:
    """確保 profile 具備 TDEE 與 insights 目標欄位（每次執行皆更新）。"""
    repo = UserProfileRepository(session)
    await repo.upsert(
        user_id,
        {
            "gender": profile.gender,
            "birthday": profile.birthday,
            "goal_type": profile.goal_type,
            "calorie_offset": profile.calorie_offset,
            "target_weight_kg": profile.target_weight_kg,
        },
    )
    logger.info(
        f"   ↳ 使用者 profile：goal={profile.goal_type}, offset={profile.calorie_offset}, "
        f"target_weight={profile.target_weight_kg} kg"
    )


def _brand_condition(brand: str | None):
    if brand is None:
        return FoodItem.brand.is_(None)
    return FoodItem.brand == brand


async def _get_or_create_food_branch(session: AsyncSession, user_id: int, food_def: FoodDef) -> FoodItem:
    name = food_def["name"]  # type: ignore[typeddict-item]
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
            calories=food_def["calories"],  # type: ignore[typeddict-item]
            protein=food_def["protein"],  # type: ignore[typeddict-item]
            fat=food_def["fat"],  # type: ignore[typeddict-item]
            carbohydrates=food_def["carbohydrates"],  # type: ignore[typeddict-item]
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


def build_diet_log(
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


def food_by_name(foods: list[FoodItem]) -> dict[str, FoodItem]:
    return {food.name: food for food in foods}


async def fetch_existing_diet_dates(session: AsyncSession, user_id: int, start: date, end: date) -> set[date]:
    range_start, range_end = utc_range_for_tpe_dates(start, end)
    stmt = select(DietLog.record_at).where(
        DietLog.user_id == user_id,
        DietLog.record_at >= range_start,
        DietLog.record_at < range_end,
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {to_tpe_calendar_day(dt) for dt in rows}
