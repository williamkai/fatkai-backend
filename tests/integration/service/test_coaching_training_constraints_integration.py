# tests/integration/service/test_coaching_training_constraints_integration.py
"""課表資料表約束整合測試：啟用中唯一、星期與組數 CHECK、順序唯一、User 刪除連帶清除。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.coaching.models import (
    CoachingRelationship,
    TrainingOverride,
    TrainingOverrideSet,
    TrainingProgram,
    TrainingProgramDaySet,
    TrainingTemplateSet,
)
from app.features.user.models import User
from app.utils.date_utils import now_utc
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import (
    ApiUserFactory,
    build_coaching_relationship,
    build_exercise,
    build_training_day,
    build_training_override,
    build_training_program,
    build_training_set_row,
    build_training_template,
)

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_DAY = date(2030, 1, 7)


class _Fixture:
    def __init__(self, coach_id: int, trainee_id: int, relationship_id: int, exercise_id: int) -> None:
        self.coach_id = coach_id
        self.trainee_id = trainee_id
        self.relationship_id = relationship_id
        self.exercise_id = exercise_id


async def _prepare(factory: ApiUserFactory, session: AsyncSession) -> _Fixture:
    coach_id = (await factory.create()).user_id
    trainee_id = (await factory.create()).user_id
    relationship = build_coaching_relationship(coach_user_id=coach_id, trainee_user_id=trainee_id)
    exercise = build_exercise(creator_id=coach_id, name=f"約束動作-{coach_id}")
    session.add_all([relationship, exercise])
    await session.flush()
    return _Fixture(coach_id, trainee_id, relationship.id, exercise.id)


async def _expect_integrity_error(session: AsyncSession, instance: object) -> None:
    async with session.begin_nested():
        session.add(instance)
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_program_given_second_active_program_will_reject_until_first_is_soft_deleted(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        fx = await _prepare(api_user_factory, session)
        first = build_training_program(relationship_id=fx.relationship_id)
        session.add(first)
        await session.flush()

        await _expect_integrity_error(session, build_training_program(relationship_id=fx.relationship_id))
        first.deleted_at = now_utc()
        await session.flush()
        session.add(build_training_program(relationship_id=fx.relationship_id))
        await session.flush()


async def test_override_given_same_active_date_will_reject_but_allow_other_date_or_after_soft_delete(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        fx = await _prepare(api_user_factory, session)
        first = build_training_override(relationship_id=fx.relationship_id, override_date=_DAY)
        session.add_all(
            [first, build_training_override(relationship_id=fx.relationship_id, override_date=_DAY + timedelta(days=1))]
        )
        await session.flush()

        await _expect_integrity_error(
            session, build_training_override(relationship_id=fx.relationship_id, override_date=_DAY)
        )
        first.deleted_at = now_utc()
        await session.flush()
        session.add(build_training_override(relationship_id=fx.relationship_id, override_date=_DAY))
        await session.flush()


async def test_program_day_given_invalid_or_duplicate_weekday_will_violate_constraints(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        fx = await _prepare(api_user_factory, session)
        program = build_training_program(relationship_id=fx.relationship_id, days=[build_training_day(weekday=1)])
        session.add(program)
        await session.flush()

        for weekday in (0, 8):
            bad = build_training_day(weekday=weekday)
            bad.program_id = program.id
            await _expect_integrity_error(session, bad)
        duplicate = build_training_day(weekday=1)
        duplicate.program_id = program.id
        await _expect_integrity_error(session, duplicate)


async def test_training_sets_given_invalid_values_or_duplicate_order_will_violate_constraints(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        fx = await _prepare(api_user_factory, session)
        template = build_training_template(coach_user_id=fx.coach_id, title="約束模板")
        session.add(template)
        await session.flush()
        valid = build_training_set_row(
            TrainingTemplateSet, exercise_id=fx.exercise_id, weight=Decimal("60.50"), rpe=Decimal("7.5")
        )
        valid.template_id = template.id
        session.add(valid)
        await session.flush()

        invalid_kwargs: list[dict[str, object]] = [
            {"reps": 0},
            {"set_order": 2, "rpe": Decimal("0.5")},
            {"set_order": 2, "rpe": Decimal("10.5")},
            {"set_order": 2, "weight": Decimal("-1")},
            {"set_order": 2, "rest_seconds": -1},
            {"set_order": 0},
            {"set_order": 1},
        ]
        for kwargs in invalid_kwargs:
            row = build_training_set_row(TrainingTemplateSet, exercise_id=fx.exercise_id, **kwargs)  # type: ignore[arg-type]
            row.template_id = template.id
            await _expect_integrity_error(session, row)


async def test_relationship_user_delete_given_program_and_override_will_cascade_all_training_rows(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        fx = await _prepare(api_user_factory, session)
        day = build_training_day(
            weekday=2, sets=[build_training_set_row(TrainingProgramDaySet, exercise_id=fx.exercise_id)]
        )
        session.add(build_training_program(relationship_id=fx.relationship_id, days=[day]))
        session.add(
            build_training_override(
                relationship_id=fx.relationship_id,
                override_date=_DAY,
                sets=[build_training_set_row(TrainingOverrideSet, exercise_id=fx.exercise_id)],
            )
        )
        await session.flush()

        await session.execute(delete(User).where(User.id == fx.trainee_id))

        for model in (
            CoachingRelationship,
            TrainingProgram,
            TrainingProgramDaySet,
            TrainingOverride,
            TrainingOverrideSet,
        ):
            assert await session.scalar(select(func.count()).select_from(model)) == 0
