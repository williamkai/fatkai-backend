# tests/integration/test_workout_atomicity.py
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions.types import NotFoundError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import Exercise, User, UserRole, WorkoutSession, WorkoutSet
from app.repositories.exercise_repo import ExerciseRepository
from app.repositories.workout_session_repo import WorkoutSessionRepository
from app.repositories.workout_set_repo import WorkoutSetRepository
from app.schemas.workout_schema import WorkoutSessionCreate, WorkoutSessionUpdate, WorkoutSetCreate
from app.services.exercise_service import ExerciseService
from app.services.workout_service import WorkoutService


async def _count(session: AsyncSession, stmt) -> int:
    result = await session.execute(stmt)
    return int(result.scalar() or 0)


async def _setup_user_and_exercises_for_update_atomicity(session: AsyncSession) -> tuple[User, int, int]:
    role = UserRole(
        name="user",
        display_name="一般會員",
        is_default=True,
        permissions=[],
    )
    session.add(role)
    await session.flush()

    user = User(
        user_uuid="33333333-3333-3333-3333-333333333333",
        email="test-user2@example.com",
        username="testuser2",
        password_hash="hashed",
        is_active=True,
        role_id=role.id,
    )
    user.role = role
    user.profile = None
    user.module_access = []
    session.add(user)
    await session.flush()

    original_exercise_a = Exercise(
        name="深蹲",
        part="腿",
        exercise_type="槓鈴",
        description=None,
        is_public=True,
        creator_id=user.id,
        last_editor_id=user.id,
        parent_id=None,
    )
    original_exercise_a.deleted_at = None
    session.add(original_exercise_a)

    original_exercise_b = Exercise(
        name="硬舉",
        part="背",
        exercise_type="槓鈴",
        description=None,
        is_public=True,
        creator_id=user.id,
        last_editor_id=user.id,
        parent_id=None,
    )
    original_exercise_b.deleted_at = None
    session.add(original_exercise_b)
    await session.flush()

    return user, original_exercise_a.id, original_exercise_b.id


async def _create_initial_workout_session(
    session: AsyncSession,
    user: User,
    original_exercise_a_id: int,
) -> tuple[int, int]:
    exercise_repo = ExerciseRepository(session)
    exercise_service = ExerciseService(exercise_repo)
    session_repo = WorkoutSessionRepository(session)
    set_repo = WorkoutSetRepository(session)

    workout_service = WorkoutService(
        db=session,
        session_repo=session_repo,
        set_repo=set_repo,
        exercise_service=exercise_service,
    )

    workout_in = WorkoutSessionCreate(
        title="update atomicity test",
        note=None,
        start_time=datetime(2026, 3, 20, 10, 0, tzinfo=UTC),
        end_time=None,
        sets=[
            WorkoutSetCreate(
                exercise_id=original_exercise_a_id,
                reps=8,
                weight=70.0,
            ),
        ],
    )

    workout_session = await workout_service.create_session(user, workout_in)
    exercise_id = (
        (
            await session.execute(
                select(WorkoutSet.exercise_id)
                .where(WorkoutSet.session_id == workout_session.id)
                .order_by(WorkoutSet.set_order)
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    assert exercise_id is not None
    return workout_session.id, int(exercise_id)


async def _assert_workout_update_rollback(
    session: AsyncSession,
    *,
    workout_session_id: int,
    expected_exercise_id: int,
    user_id: int,
    original_exercise_b_id: int,
) -> None:
    set_count = await _count(
        session,
        select(func.count()).select_from(WorkoutSet).where(WorkoutSet.session_id == workout_session_id),
    )
    assert set_count == 1

    exercise_id_in_session = (
        (await session.execute(select(WorkoutSet.exercise_id).where(WorkoutSet.session_id == workout_session_id)))
        .scalars()
        .first()
    )
    assert exercise_id_in_session == expected_exercise_id

    forked_b_count = await _count(
        session,
        select(func.count())
        .select_from(Exercise)
        .where(
            Exercise.creator_id == user_id,
            Exercise.parent_id == original_exercise_b_id,
            Exercise.is_public.is_(False),
            Exercise.deleted_at.is_(None),
        ),
    )
    assert forked_b_count == 0


@pytest.mark.asyncio
async def test_workout_create_is_atomic_on_second_set_failure() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    # -----------------------------------
    # 0) 建表 / 清表（每個測試建立所有表）
    # -----------------------------------
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # -----------------------------------
    # 1) 準備：建立 User Role / User / 原始公開 Exercise
    # -----------------------------------
    try:
        async with AsyncSessionLocal() as setup_session:
            role = UserRole(
                name="user",
                display_name="一般會員",
                is_default=True,
                permissions=[],
            )
            setup_session.add(role)
            await setup_session.flush()

            user = User(
                user_uuid="test-user-uuid-000000000000000001",
                email="test-user@example.com",
                username="testuser",
                password_hash="hashed",
                is_active=True,
                role_id=role.id,
            )
            user.role = role
            user.profile = None
            user.module_access = []
            setup_session.add(user)
            await setup_session.flush()

            original_exercise = Exercise(
                name="槓鈴臥推",
                part="胸",
                exercise_type="槓鈴",
                description=None,
                is_public=True,
                creator_id=user.id,
                last_editor_id=user.id,
                parent_id=None,
            )
            original_exercise.deleted_at = None
            setup_session.add(original_exercise)
            await setup_session.flush()

            original_exercise_id = original_exercise.id
            user_id = user.id

            user_obj = user

            await setup_session.commit()

        # -----------------------------------
        # 2) 測試：第二個 set 的 exercise_id 不存在 → 觸發 NotFoundError
        # -----------------------------------
        async with AsyncSessionLocal() as session:
            exercise_repo = ExerciseRepository(session)
            session_repo = WorkoutSessionRepository(session)
            set_repo = WorkoutSetRepository(session)

            exercise_service = ExerciseService(exercise_repo)
            workout_service = WorkoutService(
                db=session,
                session_repo=session_repo,
                set_repo=set_repo,
                exercise_service=exercise_service,
            )

            workout_in = WorkoutSessionCreate(
                title="atomic test",
                note=None,
                start_time=datetime(2026, 3, 20, 9, 0, tzinfo=UTC),
                end_time=None,
                sets=[
                    WorkoutSetCreate(
                        exercise_id=original_exercise_id,
                        reps=8,
                        weight=80.0,
                        set_order=1,
                    ),
                    WorkoutSetCreate(exercise_id=999999, reps=8, weight=80.0, set_order=2),
                ],
            )

            with pytest.raises(NotFoundError, match="找不到該動作項目"):
                async with session.begin():
                    await workout_service.create_session(user_obj, workout_in)

            # transaction 已 rollback；不應該留下任何 workout_sessions / workout_sets / forked exercise
            session_count = await _count(
                session,
                select(func.count()).select_from(WorkoutSession).where(WorkoutSession.user_id == user_id),
            )
            assert session_count == 0

            set_count = await _count(
                session,
                select(func.count())
                .select_from(WorkoutSet)
                .join(WorkoutSession)
                .where(WorkoutSession.user_id == user_id),
            )
            assert set_count == 0

            forked_ex_count = await _count(
                session,
                select(func.count())
                .select_from(Exercise)
                .where(
                    Exercise.creator_id == user_id,
                    Exercise.parent_id == original_exercise_id,
                    Exercise.is_public.is_(False),
                    Exercise.deleted_at.is_(None),
                ),
            )
            assert forked_ex_count == 0
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


@pytest.mark.asyncio
async def test_workout_update_is_atomic_on_second_set_failure() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    try:
        async with AsyncSessionLocal() as setup_session:
            user, original_exercise_a_id, original_exercise_b_id = await _setup_user_and_exercises_for_update_atomicity(
                setup_session
            )
            workout_session_id, forked_exercise_a_id = await _create_initial_workout_session(
                setup_session,
                user,
                original_exercise_a_id,
            )
            user_id = user.id
            await setup_session.commit()

        async with AsyncSessionLocal() as session:
            exercise_repo = ExerciseRepository(session)
            exercise_service = ExerciseService(exercise_repo)
            session_repo = WorkoutSessionRepository(session)
            set_repo = WorkoutSetRepository(session)

            workout_service = WorkoutService(
                db=session,
                session_repo=session_repo,
                set_repo=set_repo,
                exercise_service=exercise_service,
            )

            update_in = WorkoutSessionUpdate(
                sets=[
                    WorkoutSetCreate(
                        exercise_id=original_exercise_b_id,
                        reps=8,
                        weight=80.0,
                    ),
                    WorkoutSetCreate(
                        exercise_id=999999,  # failing set
                        reps=8,
                        weight=80.0,
                    ),
                ],
            )

            with pytest.raises(NotFoundError, match="找不到該動作項目"):
                async with session.begin():
                    await workout_service.update_session(workout_session_id, user, update_in)

            await _assert_workout_update_rollback(
                session,
                workout_session_id=workout_session_id,
                expected_exercise_id=forked_exercise_a_id,
                user_id=user_id,
                original_exercise_b_id=original_exercise_b_id,
            )
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()
