from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import AccessDeniedError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import Exercise, User, UserProfile, UserRole, WorkoutSession, WorkoutSet
from app.repositories.exercise_repo import ExerciseRepository
from app.schemas.exercise_schema import ExerciseCreate, ExerciseUpdate
from app.services.exercise_service import ExerciseService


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
async def test_exercise_fork_creates_private_derived() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            creator = await _make_user(
                session,
                user_uuid="77777777-7777-7777-7777-777777777777",
                email="creator@example.com",
                username="creator",
                role=role,
            )
            other_user = await _make_user(
                session,
                user_uuid="88888888-8888-8888-8888-888888888888",
                email="other@example.com",
                username="other",
                role=role,
            )

            exercise_service = ExerciseService(ExerciseRepository(session))

            original = await exercise_service.create_exercise(
                creator,
                ExerciseCreate(name="槓鈴臥推", part="胸", exercise_type="槓鈴", description=None),
            )
            assert original.is_public is True
            assert original.creator_id == creator.id
            assert original.parent_id is None

            forked_by_creator = await exercise_service.fork_exercise(original.id, creator)
            assert forked_by_creator.id != original.id
            assert forked_by_creator.is_public is False
            assert forked_by_creator.creator_id == creator.id
            assert forked_by_creator.parent_id == original.id

            forked_by_other = await exercise_service.fork_exercise(original.id, other_user)
            assert forked_by_other.id != original.id
            assert forked_by_other.creator_id == other_user.id
            assert forked_by_other.parent_id == original.id
            assert forked_by_other.is_public is False
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_exercise_update_public_allowed_and_last_editor_updated() -> None:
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
                user_uuid="99999999-9999-9999-9999-999999999999",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            exercise_service = ExerciseService(ExerciseRepository(session))
            original = await exercise_service.create_exercise(
                user1,
                ExerciseCreate(name="深蹲", part="腿", exercise_type="槓鈴", description=None),
            )

            updated = await exercise_service.update_exercise(
                original.id,
                user2,
                ExerciseUpdate(name="深蹲 (高腳杯)"),
            )
            assert updated.id == original.id
            assert updated.last_editor_id == user2.id
            assert updated.name == "深蹲 (高腳杯)"
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_exercise_update_private_denied_for_non_creator() -> None:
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
                user_uuid="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                email="user1@example.com",
                username="user1",
                role=role,
            )
            user2 = await _make_user(
                session,
                user_uuid="cccccccc-cccc-cccc-cccc-cccccccccccc",
                email="user2@example.com",
                username="user2",
                role=role,
            )

            exercise_service = ExerciseService(ExerciseRepository(session))
            original = await exercise_service.create_exercise(
                user1,
                ExerciseCreate(name="硬舉", part="背", exercise_type="槓鈴", description=None),
            )

            private_for_user2 = await exercise_service.fork_exercise(original.id, user2)
            assert private_for_user2.is_public is False
            assert private_for_user2.creator_id == user2.id
            assert private_for_user2.parent_id == original.id

            with pytest.raises(AccessDeniedError, match="您無權查看此私人動作"):
                await exercise_service.update_exercise(private_for_user2.id, user1, ExerciseUpdate(name="x"))
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_exercise_fork_is_idempotent_for_same_user() -> None:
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
                user_uuid="12121212-1212-1212-1212-121212121212",
                email="user1@example.com",
                username="user1",
                role=role,
            )

            exercise_service = ExerciseService(ExerciseRepository(session))
            original = await exercise_service.create_exercise(
                user_obj,
                ExerciseCreate(name="引體向上", part="背", exercise_type="徒手", description=None),
            )

            fork1 = await exercise_service.fork_exercise(original.id, user_obj)
            fork2 = await exercise_service.fork_exercise(original.id, user_obj)

            assert fork1.id == fork2.id
            assert fork1.is_public is False
            assert fork1.parent_id == original.id

            derived_count = (
                (
                    await session.execute(
                        select(Exercise.id).where(
                            Exercise.creator_id == user_obj.id,
                            Exercise.parent_id == original.id,
                            Exercise.is_public.is_(False),
                            Exercise.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(derived_count) == 1
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_exercise_delete_soft_and_hard() -> None:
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
                user_uuid="34343434-3434-3434-3434-343434343434",
                email="user@example.com",
                username="user",
                role=role,
            )

            exercise_service = ExerciseService(ExerciseRepository(session))

            # 1) 軟刪除：有 WorkoutSet 依賴
            public_ex = await exercise_service.create_exercise(
                user_obj,
                ExerciseCreate(name="伏地挺身", part="胸", exercise_type="徒手", description=None),
            )
            private_ex_soft = await exercise_service.fork_exercise(public_ex.id, user_obj)
            assert private_ex_soft.is_public is False

            workout_session = WorkoutSession(
                user_id=user_obj.id,
                title=None,
                note=None,
                start_time=datetime(2026, 3, 20, 9, 0, tzinfo=UTC),
                end_time=None,
            )
            session.add(workout_session)
            await session.flush()

            workout_set = WorkoutSet(
                session_id=workout_session.id,
                exercise_id=private_ex_soft.id,
                set_order=1,
                weight=10.0,
                reps=20,
                rpe=None,
                rest_seconds=None,
            )
            session.add(workout_set)
            await session.flush()

            assert await exercise_service.delete_exercise(private_ex_soft.id, user_obj) is True

            soft_ex = (
                (await session.execute(select(Exercise).where(Exercise.id == private_ex_soft.id))).scalars().first()
            )
            assert soft_ex is not None
            assert soft_ex.deleted_at is not None

            # 2) 硬刪除：沒有依賴
            public_ex2 = await exercise_service.create_exercise(
                user_obj,
                ExerciseCreate(name="仰臥起坐", part="核心", exercise_type="徒手", description=None),
            )
            private_ex_hard = await exercise_service.fork_exercise(public_ex2.id, user_obj)
            assert private_ex_hard.is_public is False

            assert await exercise_service.delete_exercise(private_ex_hard.id, user_obj) is True

            hard_ex_count = (
                await session.execute(
                    select(func.count()).select_from(Exercise).where(Exercise.id == private_ex_hard.id)
                )
            ).scalar_one()
            assert hard_ex_count == 0
    finally:
        await _drop_schema()
