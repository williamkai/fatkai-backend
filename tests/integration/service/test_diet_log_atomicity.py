from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import NotFoundError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import DietLog, FoodItem, User, UserProfile, UserRole
from app.repositories.diet_log_repo import DietLogRepository
from app.repositories.food_item_repo import FoodItemRepository
from app.schemas.diet_log_schema import DietLogCreate
from app.schemas.food_item_schema import FoodCreate
from app.services.diet_log_service import DietLogService
from app.services.food_item_service import FoodItemService


async def _count(session: AsyncSession, stmt) -> int:
    result = await session.execute(stmt)
    return int(result.scalar() or 0)


async def _create_schema() -> None:
    # 先釋放舊連線池，避免與前一個整合測試檔的 event loop 重用造成
    # "Future attached to a different loop" 的間歇性錯誤。
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.mark.asyncio
async def test_diet_log_create_logs_batch_is_atomic_on_second_item_failure() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        # -----------------------------------
        # 0) Setup：建立角色/使用者/原始公開食物並 commit
        # -----------------------------------
        async with AsyncSessionLocal() as setup_session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            setup_session.add(role)
            await setup_session.flush()

            user = User(
                user_uuid="22222222-2222-2222-2222-222222222222",
                email="user@example.com",
                username="user",
                password_hash="hashed",
                is_active=True,
                role_id=role.id,
            )
            user.role = role
            user.module_access = []
            user.profile = UserProfile(
                nickname=None,
                purpose=None,
                gender="M",
                birthday=datetime(1995, 6, 1, tzinfo=UTC).date(),
                avatar_url=None,
            )
            setup_session.add(user)
            await setup_session.flush()

            food_service = FoodItemService(FoodItemRepository(setup_session))
            original_food = await food_service.create_food(
                user,
                FoodCreate(
                    name="蘋果",
                    brand=None,
                    description=None,
                    serving_amount=100.0,
                    serving_unit="g",
                    total_servings=1.0,
                    calories=52.0,
                    protein=0.3,
                    fat=0.2,
                    carbohydrates=14.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            await setup_session.commit()

        # -----------------------------------
        # 1) Atomicity 測試：第二筆 item 的 food_item_id 不存在 → 回滾整批
        # -----------------------------------
        async with AsyncSessionLocal() as session:
            diet_repo = DietLogRepository(session)
            food_repo = FoodItemRepository(session)
            food_item_service = FoodItemService(food_repo)
            diet_service = DietLogService(db=session, diet_log_repo=diet_repo, food_item_service=food_item_service)

            user_id = user.id  # from setup session context

            batch = [
                DietLogCreate(
                    food_item_id=original_food.id,
                    serving_count=1.0,
                    meal_type="breakfast",
                    record_at=datetime(2026, 3, 20, 9, 0, tzinfo=UTC),
                ),
                DietLogCreate(
                    food_item_id=9999999,  # 不存在的食物項目
                    serving_count=1.0,
                    meal_type="breakfast",
                    record_at=datetime(2026, 3, 20, 9, 10, tzinfo=UTC),
                ),
            ]

            with pytest.raises(NotFoundError, match="找不到該食物項目"):
                async with session.begin():
                    await diet_service.create_logs_batch(user, batch)

            # -----------------------------------
            # 2) 斷言：回滾後不應留下 diet_logs / forked foods
            # -----------------------------------
            diet_count = await _count(
                session,
                select(func.count()).select_from(DietLog).where(DietLog.user_id == user_id),
            )
            assert diet_count == 0

            forked_food_count = await _count(
                session,
                select(func.count())
                .select_from(FoodItem)
                .where(
                    FoodItem.creator_id == user_id,
                    FoodItem.parent_id == original_food.id,
                    FoodItem.is_public.is_(False),
                ),
            )
            assert forked_food_count == 0
    finally:
        await _drop_schema()
