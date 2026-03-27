from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import AccessDeniedError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import DietLog, FoodItem, User, UserProfile, UserRole
from app.repositories.diet_log_repo import DietLogRepository
from app.repositories.food_item_repo import FoodItemRepository
from app.schemas.diet_log_schema import DietLogCreate, DietLogUpdate
from app.schemas.food_item_schema import FoodCreate
from app.services.diet_log_service import DietLogService
from app.services.food_item_service import FoodItemService


async def _create_schema() -> None:
    await engine.dispose()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _make_user(session: AsyncSession, *, user_uuid: str, email: str, username: str, role: UserRole) -> User:
    user = User(
        user_uuid=user_uuid,
        email=email,
        username=username,
        password_hash="hashed",
        is_active=True,
        role_id=role.id,
    )
    user.role = role
    user.profile = UserProfile(
        nickname=None,
        purpose=None,
        gender="M",
        birthday=datetime(1995, 6, 1, tzinfo=UTC).date(),
        avatar_url=None,
    )
    user.module_access = []
    session.add(user)
    await session.flush()
    return user


@pytest.mark.asyncio
async def test_diet_log_create_forks_food_and_sets_snapshot() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user = await _make_user(
                session,
                user_uuid="44444444-4444-4444-4444-444444444444",
                email="user@example.com",
                username="user",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            diet_service = DietLogService(
                db=session,
                diet_log_repo=DietLogRepository(session),
                food_item_service=food_service,
            )

            original_food = await food_service.create_food(
                user,
                FoodCreate(
                    name="香蕉",
                    brand=None,
                    description=None,
                    serving_amount=1.0,
                    serving_unit="根",
                    total_servings=1.0,
                    calories=105.0,
                    protein=1.3,
                    fat=0.4,
                    carbohydrates=27.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            diet = await diet_service.create_log(
                user,
                DietLogCreate(
                    food_item_id=original_food.id,
                    serving_count=2.0,
                    meal_type="breakfast",
                    record_at=datetime(2026, 3, 20, 8, 0, tzinfo=UTC),
                ),
            )

            forked_food = await session.execute(select(FoodItem).where(FoodItem.id == diet.food_item_id))
            forked_food_obj = forked_food.scalars().first()
            assert forked_food_obj is not None
            assert forked_food_obj.is_public is False
            assert forked_food_obj.parent_id == original_food.id

            assert diet.snapshot_food_name == forked_food_obj.name
            assert diet.snapshot_unit == forked_food_obj.serving_unit
            assert diet.logged_calories == pytest.approx(forked_food_obj.calories * 2.0)
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_diet_log_update_serving_count_recalculates_nutrients() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user = await _make_user(
                session,
                user_uuid="55555555-5555-5555-5555-555555555555",
                email="user@example.com",
                username="user",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            diet_service = DietLogService(
                db=session,
                diet_log_repo=DietLogRepository(session),
                food_item_service=food_service,
            )

            original_food = await food_service.create_food(
                user,
                FoodCreate(
                    name="雞胸肉",
                    brand=None,
                    description=None,
                    serving_amount=100.0,
                    serving_unit="g",
                    total_servings=1.0,
                    calories=165.0,
                    protein=31.0,
                    fat=3.6,
                    carbohydrates=0.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            diet = await diet_service.create_log(
                user,
                DietLogCreate(
                    food_item_id=original_food.id,
                    serving_count=1.0,
                    meal_type="lunch",
                    record_at=datetime(2026, 3, 20, 12, 0, tzinfo=UTC),
                ),
            )

            updated = await diet_service.update_log(
                diet.id,
                user,
                DietLogUpdate(serving_count=3.0),
            )

            forked_food_obj = (
                (await session.execute(select(FoodItem).where(FoodItem.id == updated.food_item_id))).scalars().first()
            )
            assert forked_food_obj is not None

            assert updated.serving_count == 3.0
            assert updated.logged_calories == pytest.approx(forked_food_obj.calories * 3.0)
            assert updated.logged_protein == pytest.approx(forked_food_obj.protein * 3.0)
            assert updated.logged_fat == pytest.approx(forked_food_obj.fat * 3.0)
            assert updated.logged_carbs == pytest.approx(forked_food_obj.carbohydrates * 3.0)
            assert updated.logged_sodium == pytest.approx((forked_food_obj.sodium or 0.0) * 3.0)
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_diet_log_delete_denied_for_non_owner() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user1 = await _make_user(
                session,
                user_uuid="66666666-6666-6666-6666-666666666666",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="77777777-7777-7777-7777-777777777777",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            diet_service = DietLogService(
                db=session,
                diet_log_repo=DietLogRepository(session),
                food_item_service=food_service,
            )

            original_food = await food_service.create_food(
                user1,
                FoodCreate(
                    name="豆腐",
                    brand=None,
                    description=None,
                    serving_amount=100.0,
                    serving_unit="g",
                    total_servings=1.0,
                    calories=70.0,
                    protein=8.0,
                    fat=4.0,
                    carbohydrates=2.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            diet = await diet_service.create_log(
                user1,
                DietLogCreate(
                    food_item_id=original_food.id,
                    serving_count=1.0,
                    meal_type="dinner",
                    record_at=datetime(2026, 3, 20, 18, 0, tzinfo=UTC),
                ),
            )

            with pytest.raises(AccessDeniedError, match="無權刪除此紀錄"):
                await diet_service.delete_log(diet.id, user2)

            remaining = await session.execute(select(func.count()).select_from(DietLog).where(DietLog.id == diet.id))
            assert int(remaining.scalar() or 0) == 1
    finally:
        await _drop_schema()
