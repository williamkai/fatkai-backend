from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import ActivityLevel
from app.core.exceptions.types import AccessDeniedError, ConflictError
from app.database.base import Base
from app.database.postgres import AsyncSessionLocal, engine
from app.models import User, UserProfile, UserRole
from app.repositories.body_metric_log_repo import BodyMetricLogRepository
from app.schemas.body_metric_schema import BodyMetricCreate, BodyMetricUpdate
from app.services.body_metric_service import BodyMetricService


async def _create_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    # 避免 asyncpg pool 連線被跨 event loop 重用，導致
    # "Future attached to a different loop" 的間歇性錯誤。
    await engine.dispose()


async def _make_user(
    session: AsyncSession,
    *,
    user_uuid: str,
    email: str,
    username: str,
    role: UserRole,
    gender: str,
    birthday: date,
) -> User:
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
        gender=gender,
        birthday=birthday,
        avatar_url=None,
    )
    session.add(user)
    await session.flush()
    return user


@pytest.mark.asyncio
async def test_body_metric_create_conflict_same_date() -> None:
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
                user_uuid="dddddddd-dddd-dddd-dddd-dddddddddddd",
                email="user@example.com",
                username="user",
                role=role,
                gender="M",
                birthday=date(1995, 6, 1),
            )

            metric_service = BodyMetricService(BodyMetricLogRepository(session))

            target_date = date(2026, 3, 20)
            created = await metric_service.create_log(
                user,
                BodyMetricCreate(
                    record_date=target_date,
                    weight=70.0,
                    height=175.0,
                    body_fat=15.5,
                    activity_level=ActivityLevel.LIGHT,
                ),
            )
            assert created.record_date == target_date
            assert created.bmr is not None
            assert created.tdee is not None

            with pytest.raises(ConflictError, match="該日期已存在身體數據紀錄"):
                await metric_service.create_log(
                    user,
                    BodyMetricCreate(
                        record_date=target_date,
                        weight=71.0,
                        height=175.0,
                        body_fat=15.0,
                        activity_level=ActivityLevel.LIGHT,
                    ),
                )
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_body_metric_update_recalculates_bmr_and_tdee_on_weight_change() -> None:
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
                user_uuid="eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
                email="user@example.com",
                username="user",
                role=role,
                gender="F",
                birthday=date(1992, 2, 2),
            )
            other_user = await _make_user(
                session,
                user_uuid="ffffffff-ffff-ffff-ffff-ffffffffffff",
                email="other@example.com",
                username="other",
                role=role,
                gender="F",
                birthday=date(1992, 2, 2),
            )

            metric_service = BodyMetricService(BodyMetricLogRepository(session))
            target_date = date(2026, 3, 21)
            created = await metric_service.create_log(
                user,
                BodyMetricCreate(
                    record_date=target_date,
                    weight=70.0,
                    height=170.0,
                    body_fat=16.0,
                    activity_level=ActivityLevel.MODERATE,
                ),
            )
            created_bmr = created.bmr
            created_tdee = created.tdee

            updated = await metric_service.update_log(
                created.id,
                user,
                BodyMetricUpdate(weight=71.0),
            )
            assert updated.id == created.id
            assert updated.weight == 71.0
            assert updated.bmr is not None
            assert updated.tdee is not None
            assert updated.bmr != created_bmr
            assert updated.tdee != created_tdee

            # 其他使用者不允許更新
            with pytest.raises(AccessDeniedError, match="無權修改此紀錄"):
                await metric_service.update_log(
                    created.id,
                    other_user,
                    BodyMetricUpdate(weight=72.0),
                )
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_body_metric_delete_denied_for_non_owner() -> None:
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
                user_uuid="12121212-1212-1212-1212-121212121212",
                email="user@example.com",
                username="user",
                role=role,
                gender="M",
                birthday=date(1990, 1, 1),
            )
            other_user = await _make_user(
                session,
                user_uuid="34343434-3434-3434-3434-343434343434",
                email="other@example.com",
                username="other",
                role=role,
                gender="M",
                birthday=date(1990, 1, 1),
            )

            metric_service = BodyMetricService(BodyMetricLogRepository(session))
            created = await metric_service.create_log(
                user,
                BodyMetricCreate(
                    record_date=date(2026, 3, 22),
                    weight=80.0,
                    height=180.0,
                    body_fat=18.0,
                    activity_level=ActivityLevel.ACTIVE,
                ),
            )

            with pytest.raises(AccessDeniedError, match="無權刪除此紀錄"):
                await metric_service.delete_log(created.id, other_user)
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_body_metric_profile_missing_sets_bmr_tdee_none() -> None:
    if settings.MODE != "testing":
        pytest.skip("testing MODE only")

    await _create_schema()
    try:
        async with AsyncSessionLocal() as session:
            role = UserRole(name="user", display_name="一般會員", is_default=True, permissions=[])
            session.add(role)
            await session.flush()

            # 缺少性別或生日時，Service 會把 BMR/TDEE 設為 None
            user = await _make_user(
                session,
                user_uuid="56565656-5656-5656-5656-565656565656",
                email="user@example.com",
                username="user",
                role=role,
                gender="M",
                birthday=date(1990, 1, 1),
            )
            user.profile.gender = None
            await session.flush()

            metric_service = BodyMetricService(BodyMetricLogRepository(session))

            created = await metric_service.create_log(
                user,
                BodyMetricCreate(
                    record_date=date(2026, 3, 24),
                    weight=75.0,
                    height=170.0,
                    body_fat=15.0,
                    activity_level=ActivityLevel.LIGHT,
                ),
            )
            assert created.bmr is None
            assert created.tdee is None
    finally:
        await _drop_schema()


@pytest.mark.asyncio
async def test_body_metric_update_height_triggers_recalculation() -> None:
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
                user_uuid="78787878-7878-7878-7878-787878787878",
                email="user@example.com",
                username="user",
                role=role,
                gender="M",
                birthday=date(1993, 4, 4),
            )

            metric_service = BodyMetricService(BodyMetricLogRepository(session))
            target_date = date(2026, 3, 25)
            created = await metric_service.create_log(
                user,
                BodyMetricCreate(
                    record_date=target_date,
                    weight=70.0,
                    height=165.0,
                    body_fat=12.0,
                    activity_level=ActivityLevel.MODERATE,
                ),
            )
            created_bmr = created.bmr
            created_tdee = created.tdee

            updated = await metric_service.update_log(
                created.id,
                user,
                BodyMetricUpdate(height=168.0),
            )

            assert updated.height == 168.0
            assert updated.bmr is not None
            assert updated.tdee is not None
            assert updated.bmr != created_bmr
            assert updated.tdee != created_tdee
    finally:
        await _drop_schema()

