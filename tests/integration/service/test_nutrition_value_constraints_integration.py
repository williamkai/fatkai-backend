# tests/integration/service/test_nutrition_value_constraints_integration.py
"""Nutrition 數值 CHECK 約束整合測試：營養素不得為負、餐別限定四種合法值。"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.nutrition.models import DietLog, FoodItem
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, build_diet_log, build_food_item

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]

_REQUIRED_FOOD_COLUMNS = ["calories", "protein", "fat", "carbohydrates"]
_NULLABLE_FOOD_COLUMNS = ["saturated_fat", "trans_fat", "sugar", "fiber", "sodium", "caffeine"]
_DIET_LOG_COLUMNS = ["logged_calories", "logged_protein", "logged_fat", "logged_carbs", "logged_sodium"]


async def _flush_expecting_integrity_error(session: AsyncSession, instance: object, constraint: str) -> None:
    async with session.begin_nested():
        session.add(instance)
        with pytest.raises(IntegrityError, match=constraint):
            await session.flush()


def _food(column: str, value: Decimal | None) -> FoodItem:
    food = build_food_item(name=f"食物{column}")
    setattr(food, column, value)
    return food


@pytest.mark.parametrize("column", _REQUIRED_FOOD_COLUMNS + _NULLABLE_FOOD_COLUMNS)
async def test_food_item_given_negative_nutrient_will_reject(
    column: str,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        await _flush_expecting_integrity_error(
            session, _food(column, Decimal("-1")), f"ck_food_item_{column}_non_negative"
        )


@pytest.mark.parametrize("column", _REQUIRED_FOOD_COLUMNS + _NULLABLE_FOOD_COLUMNS)
async def test_food_item_given_zero_nutrient_will_accept(
    column: str,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        session.add(_food(column, Decimal("0")))
        await session.flush()


@pytest.mark.parametrize("column", _NULLABLE_FOOD_COLUMNS)
async def test_food_item_given_null_optional_nutrient_will_accept(
    column: str,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    async with transactional_session_factory() as session:
        session.add(_food(column, None))
        await session.flush()


async def _diet_log(session: AsyncSession, user_id: int) -> DietLog:
    food = build_food_item(name="紀錄用食物")
    session.add(food)
    await session.flush()
    return build_diet_log(user_id=user_id, food_item_id=food.id, name="快照", calories=Decimal("100.0"))


@pytest.mark.parametrize("column", _DIET_LOG_COLUMNS)
async def test_diet_log_given_negative_logged_value_will_reject(
    column: str,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        log = await _diet_log(session, user_id)
        setattr(log, column, Decimal("-1"))
        await _flush_expecting_integrity_error(session, log, f"ck_diet_log_{column}_non_negative")


@pytest.mark.parametrize("column", _DIET_LOG_COLUMNS)
async def test_diet_log_given_zero_logged_value_will_accept(
    column: str,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        log = await _diet_log(session, user_id)
        setattr(log, column, Decimal("0"))
        session.add(log)
        await session.flush()


async def test_diet_log_given_unknown_meal_type_will_reject(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        log = await _diet_log(session, user_id)
        log.meal_type = "brunch"
        await _flush_expecting_integrity_error(session, log, "ck_diet_log_meal_type")


@pytest.mark.parametrize("meal_type", ["breakfast", "lunch", "dinner", "snack"])
async def test_diet_log_given_valid_meal_type_will_accept(
    meal_type: str,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        log = await _diet_log(session, user_id)
        log.meal_type = meal_type
        session.add(log)
        await session.flush()
