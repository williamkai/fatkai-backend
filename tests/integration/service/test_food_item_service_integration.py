from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import AccessDeniedError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import FoodItem, User, UserProfile, UserRole
from app.repositories.food_item_repo import FoodItemRepository
from app.schemas.food_item_schema import FoodCreate, FoodUpdate
from app.services.food_item_service import FoodItemService


async def _count(session: AsyncSession, model, where_clause) -> int:
    from sqlalchemy import func, select

    stmt = select(func.count()).select_from(model).where(where_clause)
    result = await session.execute(stmt)
    return int(result.scalar() or 0)


async def _create_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    # 避免 asyncpg pool 連線被跨 event loop 重用，導致
    # "Future attached to a different loop" 的間歇性錯誤。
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
    # 本測試不需要 module 權限；留空即可。
    user.module_access = []
    user.profile = UserProfile(
        nickname=None,
        purpose=None,
        gender="M",
        birthday=datetime(2000, 1, 1, tzinfo=UTC).date(),
        avatar_url=None,
    )
    session.add(user)
    await session.flush()
    return user


@pytest.mark.asyncio
async def test_food_item_fork_creates_private_derived() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user_obj = await _make_user(
                session,
                user_uuid="11111111-1111-1111-1111-111111111111",
                email="user1@example.com",
                username="user1",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))

            original = await food_service.create_food(
                user_obj,
                FoodCreate(
                    name="大燕麥片",
                    brand="桂格",
                    description=None,
                    serving_amount=100.0,
                    serving_unit="g",
                    total_servings=1.0,
                    calories=378.0,
                    protein=13.0,
                    fat=8.0,
                    carbohydrates=67.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )
            assert original.is_public is True
            assert original.creator_id == user_obj.id

            forked = await food_service.fork_food(original.id, user_obj)
            assert forked.id != original.id
            assert forked.is_public is False
            assert forked.creator_id == user_obj.id
            assert forked.parent_id == original.id

            # 用另一位使用者 fork，應該產生私有 derived
            other_user = await _make_user(
                session,
                user_uuid="22222222-2222-2222-2222-222222222222",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            forked_other = await food_service.fork_food(original.id, other_user)
            assert forked_other.id != original.id
            assert forked_other.is_public is False
            assert forked_other.creator_id == other_user.id
            assert forked_other.parent_id == original.id
            assert forked_other.name == original.name
            assert (
                await _count(
                    session,
                    FoodItem,
                    where_clause=(
                        (FoodItem.parent_id == original.id)
                        & (FoodItem.creator_id == other_user.id)
                        & (FoodItem.is_public.is_(False))
                    ),
                )
                == 1
            )
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_food_item_update_public_allowed_and_last_editor_updated() -> None:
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
                user_uuid="33333333-3333-3333-3333-333333333333",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="44444444-4444-4444-4444-444444444444",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            original = await food_service.create_food(
                user1,
                FoodCreate(
                    name="花生醬",
                    brand=None,
                    description=None,
                    serving_amount=15.0,
                    serving_unit="g",
                    total_servings=1.0,
                    calories=95.0,
                    protein=3.0,
                    fat=8.0,
                    carbohydrates=3.5,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            updated = await food_service.update_food(
                original.id,
                user2,
                FoodUpdate(name="花生醬 (無糖)"),
            )

            assert updated.id == original.id
            assert updated.last_editor_id == user2.id
            assert updated.name == "花生醬 (無糖)"
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_food_item_update_private_denied_for_non_creator() -> None:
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
                user_uuid="55555555-5555-5555-5555-555555555555",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="66666666-6666-6666-6666-666666666666",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            original = await food_service.create_food(
                user1,
                FoodCreate(
                    name="低脂牛奶",
                    brand=None,
                    description=None,
                    serving_amount=250.0,
                    serving_unit="ml",
                    total_servings=1.0,
                    calories=120.0,
                    protein=8.0,
                    fat=2.0,
                    carbohydrates=12.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            private_for_user1 = await food_service.fork_food(original.id, user1)
            assert private_for_user1.id != original.id
            assert private_for_user1.is_public is False
            assert private_for_user1.creator_id == user1.id
            assert private_for_user1.parent_id == original.id

            private_for_user2 = await food_service.fork_food(original.id, user2)
            assert private_for_user2.id != original.id
            assert private_for_user2.creator_id == user2.id

            # user1 試圖修改 user2 的 private fork → 不允許
            with pytest.raises(AccessDeniedError, match="您無權查看此私人食物"):
                await food_service.update_food(private_for_user2.id, user1, FoodUpdate(name="x"))
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_food_item_fork_is_idempotent_for_same_user() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            user_obj = await _make_user(
                session,
                user_uuid="abababab-abab-abab-abab-abababababab",
                email="user1@example.com",
                username="user1",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            original = await food_service.create_food(
                user_obj,
                FoodCreate(
                    name="燕麥奶",
                    brand="桂格",
                    description=None,
                    serving_amount=200.0,
                    serving_unit="ml",
                    total_servings=1.0,
                    calories=120.0,
                    protein=4.0,
                    fat=2.0,
                    carbohydrates=18.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            fork1 = await food_service.fork_food(original.id, user_obj)
            fork2 = await food_service.fork_food(original.id, user_obj)

            assert fork1.id == fork2.id
            assert fork1.is_public is False
            assert fork1.parent_id == original.id

            derived_count = await _count(
                session,
                FoodItem,
                where_clause=(
                    (FoodItem.parent_id == original.id)
                    & (FoodItem.creator_id == user_obj.id)
                    & (FoodItem.is_public.is_(False))
                ),
            )
            assert derived_count == 1
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_food_item_delete_permissions() -> None:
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
                user_uuid="cdcdcdcd-cdcd-cdcd-cdcd-cdcdcdcdcdcd",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="efefefef-efef-efef-efef-efefefefefef",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            food_service = FoodItemService(FoodItemRepository(session))
            original_public = await food_service.create_food(
                user1,
                FoodCreate(
                    name="牛奶",
                    brand=None,
                    description=None,
                    serving_amount=250.0,
                    serving_unit="ml",
                    total_servings=1.0,
                    calories=80.0,
                    protein=7.0,
                    fat=3.0,
                    carbohydrates=10.0,
                    sodium=None,
                    sugar=None,
                    fiber=None,
                    saturated_fat=None,
                    trans_fat=None,
                ),
            )

            # user1 fork 成為 private；user2 不可刪除 private
            private_derived = await food_service.fork_food(original_public.id, user1)
            assert private_derived.is_public is False

            with pytest.raises(AccessDeniedError, match="您無權查看此私人食物"):
                await food_service.delete_food(private_derived.id, user2)

            # user2 刪除公開原始食物：不允許
            with pytest.raises(AccessDeniedError, match="您無權刪除此食物"):
                await food_service.delete_food(original_public.id, user2)

            # user1 自己刪除：應成功，私有 derived 會消失
            assert await food_service.delete_food(private_derived.id, user1) is True

            remaining = await _count(
                session,
                FoodItem,
                where_clause=(FoodItem.id == private_derived.id),
            )
            assert remaining == 0
    finally:
        await _drop_schema()
