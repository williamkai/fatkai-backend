import asyncio
import random
import uuid
from datetime import UTC, date, datetime, timedelta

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

# 專案內部模組
from app.shared.constants import RoleName


async def get_admin_user_id(session: AsyncSession) -> int:
    """取得 Admin 帳號 ID（多位時取 id 最小者，利於開發種子穩定）"""
    stmt = (
        select(User)
        .join(UserRole)
        .where(UserRole.name == RoleName.ADMIN)
        .order_by(User.id.asc())
        .limit(1)
    )
    result = await session.execute(stmt)
    admin_user = result.scalars().first()
    if not admin_user:
        raise RuntimeError("❌ 找不到 Admin 帳號，請先確認已執行過 app.core.bootstrap 的系統初始化。")
    logger.info(f"✅ 找到 Admin 帳號 (ID: {admin_user.id}, Email: {admin_user.email})")
    return admin_user.id


async def seed_dummy_data(session: AsyncSession, user_id: int) -> None:  # noqa: PLR0915
    # ==========================================
    # 1. 寫入食物資料 (Root 模板 -> Branch 個人分支)
    # ==========================================
    foods_data = [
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
    ]

    # 1a. 建立系統模板 (Root)
    root_foods = [
        FoodItem(
            name=f["name"],
            brand=f.get("brand"),
            serving_amount=f.get("serving_amount", 100.0),
            serving_unit=f.get("serving_unit", "g"),
            calories=f["calories"],
            protein=f["protein"],
            fat=f["fat"],
            carbohydrates=f["carbohydrates"],
            is_public=True,
            creator_id=None,  # 系統預設可為 None，或指定為管理員
        )
        for f in foods_data
    ]
    session.add_all(root_foods)
    await session.flush()  # 取得 Root IDs

    # 1b. 建立個人分支 (Branch)
    my_foods = []
    for root in root_foods:
        branch = FoodItem(
            name=root.name,
            brand=root.brand,
            serving_amount=root.serving_amount,
            serving_unit=root.serving_unit,
            calories=root.calories,
            protein=root.protein,
            fat=root.fat,
            carbohydrates=root.carbohydrates,
            is_public=False,  # 分支預設為私人
            creator_id=user_id,  # 擁有者為該使用者
            parent_id=root.id,  # 指向系統模板
        )
        my_foods.append(branch)
    session.add_all(my_foods)
    await session.flush()  # 取得 Branch IDs
    logger.info(f"   ↳ 準備寫入 {len(root_foods)} 筆食物模板與 {len(my_foods)} 筆食物分支")

    # ==========================================
    # 2. 寫入健身動作 (Root 模板 -> Branch 個人分支)
    # ==========================================
    exercises_data = [
        {"name": "槓鈴深蹲", "part": "腿部", "exercise_type": "槓鈴"},
        {"name": "槓鈴臥推", "part": "胸部", "exercise_type": "槓鈴"},
        {"name": "滑輪下拉", "part": "背部", "exercise_type": "機械"},
    ]

    # 2a. 建立系統模板 (Root)
    root_exercises = [Exercise(**ex, is_public=True, creator_id=None) for ex in exercises_data]
    session.add_all(root_exercises)
    await session.flush()

    # 2b. 建立個人分支 (Branch)
    my_exercises = []
    for root in root_exercises:
        branch = Exercise(
            name=root.name,
            part=root.part,
            exercise_type=root.exercise_type,
            is_public=False,
            creator_id=user_id,
            parent_id=root.id,  # 指向系統模板
        )
        my_exercises.append(branch)
    session.add_all(my_exercises)
    await session.flush()
    logger.info(f"   ↳ 準備寫入 {len(root_exercises)} 筆動作模板與 {len(my_exercises)} 筆動作分支")

    # ==========================================
    # 3. 寫入過去 30 天的身體數據 (BodyMetricLog)
    # ==========================================
    new_metrics = []
    base_weight = 75.0
    base_fat = 20.0
    thirty_days_ago = date.today() - timedelta(days=30)

    stmt = select(BodyMetricLog.record_date).where(
        BodyMetricLog.user_id == user_id, BodyMetricLog.record_date >= thirty_days_ago
    )
    existing_dates = set((await session.execute(stmt)).scalars().all())

    for i in range(30):
        record_date = date.today() - timedelta(days=29 - i)
        if record_date in existing_dates:
            continue

        weight = round(base_weight - (i * 0.05) + random.uniform(-0.4, 0.4), 1)  # noqa: S311
        body_fat = round(base_fat - (i * 0.02) + random.uniform(-0.2, 0.2), 1)  # noqa: S311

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
        logger.info(f"   ↳ 準備寫入 {len(new_metrics)} 筆身體數據")

    # ==========================================
    # 4. 寫入近 7 天的飲食紀錄 (DietLog)
    # ==========================================
    diet_logs = []
    for i in range(7):
        target_date = datetime.now(UTC) - timedelta(days=6 - i)

        # ⚠️ 這裡改用 my_foods (個人分支) 進行紀錄
        daily_foods = random.choices(my_foods, k=3)  # noqa: S311
        meal_types = ["breakfast", "lunch", "dinner"]

        for meal, food in zip(meal_types, daily_foods, strict=False):
            serving_count = round(random.uniform(1.0, 2.5), 1)  # noqa: S311

            diet_logs.append(
                DietLog(
                    user_id=user_id,
                    food_item_id=food.id,  # 關聯到分支的 ID
                    meal_type=meal,
                    record_at=target_date,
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
            )
    session.add_all(diet_logs)
    logger.info(f"   ↳ 準備寫入 {len(diet_logs)} 筆飲食紀錄 (近 7 天)")

    # ==========================================
    # 5. 寫入近 7 天的健身紀錄 (WorkoutSession & WorkoutSet)
    # ==========================================
    sessions = []
    workout_days = [6, 4, 2]
    titles = ["推胸日", "練腿日", "拉背日"]

    for days_ago, title in zip(workout_days, titles, strict=False):
        start_time = datetime.now(UTC) - timedelta(days=days_ago)
        end_time = start_time + timedelta(hours=1)

        session_obj = WorkoutSession(
            user_id=user_id,
            title=title,
            start_time=start_time,
            end_time=end_time,
            note="開發環境自動產生",
            client_uuid=str(uuid.uuid4()),
        )
        sessions.append(session_obj)

    session.add_all(sessions)
    await session.flush()

    sets = []
    for session_obj in sessions:
        # ⚠️ 這裡改用 my_exercises (個人分支) 進行紀錄
        chosen_exercises = random.sample(my_exercises, k=2)  # noqa: S311
        set_order = 1
        for ex in chosen_exercises:
            for _ in range(3):
                sets.append(
                    WorkoutSet(
                        session_id=session_obj.id,
                        exercise_id=ex.id,  # 關聯到分支的 ID
                        set_order=set_order,
                        weight=round(random.uniform(20.0, 60.0), 1),  # noqa: S311
                        reps=random.randint(8, 12),  # noqa: S311
                        rpe=8.0,
                        rest_seconds=90,
                        client_uuid=str(uuid.uuid4()),
                    )
                )
                set_order += 1

    session.add_all(sets)
    logger.info(f"   ↳ 準備寫入 {len(sessions)} 筆訓練場次與 {len(sets)} 筆訓練組數")

    logger.info("✅ 假資料處理階段完成 (等待 Commit)")


async def main() -> None:
    logger.info("🚀 開始執行開發環境資料填充 (Seeder)...")
    async with AsyncSessionLocal() as session, transactional(session):
        admin_id = await get_admin_user_id(session)
        await seed_dummy_data(session, admin_id)
    logger.info("🎉 Seeder 執行完畢！假資料已成功寫入資料庫。")


if __name__ == "__main__":
    asyncio.run(main())
