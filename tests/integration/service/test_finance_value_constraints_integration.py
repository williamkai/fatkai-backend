# tests/integration/service/test_finance_value_constraints_integration.py
"""Finance 數值 CHECK 約束整合測試：金額須為正、轉帳不得指向同一帳戶、帳戶不得以自己為父層。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.models import (
    FinanceAccount,
    FinanceBudget,
    FinanceBudgetItem,
    FinanceCategory,
    FinanceGoal,
    FinanceTransaction,
)
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _account(session: AsyncSession, user_id: int) -> FinanceAccount:
    account = FinanceAccount(user_id=user_id, name=f"帳戶{uuid4().hex[:8]}", account_type="cash", client_uuid=uuid4())
    session.add(account)
    await session.flush()
    return account


async def _flush_expecting_integrity_error(session: AsyncSession, instance: object, constraint: str) -> None:
    async with session.begin_nested():
        session.add(instance)
        with pytest.raises(IntegrityError, match=constraint):
            await session.flush()


def _goal(user_id: int, account_id: int, target: str) -> FinanceGoal:
    return FinanceGoal(
        user_id=user_id,
        name="目標",
        target_amount=Decimal(target),
        linked_account_id=account_id,
        client_uuid=uuid4(),
    )


def _budget(user_id: int, total_limit: str | None) -> FinanceBudget:
    return FinanceBudget(
        user_id=user_id,
        name=f"預算{uuid4().hex[:8]}",
        total_limit_amount=None if total_limit is None else Decimal(total_limit),
        client_uuid=uuid4(),
    )


def _transaction(user_id: int, account_id: int, transfer_account_id: int | None) -> FinanceTransaction:
    return FinanceTransaction(
        user_id=user_id,
        account_id=account_id,
        transaction_type="transfer" if transfer_account_id is not None else "expense",
        amount=Decimal("10.00"),
        transaction_at=datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        transfer_account_id=transfer_account_id,
        client_uuid=uuid4(),
    )


@pytest.mark.parametrize("target", ["0", "-1.00"])
async def test_goal_given_non_positive_target_amount_will_reject(
    target: str,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        account = await _account(session, user_id)
        await _flush_expecting_integrity_error(
            session, _goal(user_id, account.id, target), "ck_finance_goal_target_amount_positive"
        )


async def test_goal_given_positive_target_and_negative_current_amount_will_accept(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        account = await _account(session, user_id)
        goal = _goal(user_id, account.id, "0.01")
        goal.current_amount = Decimal("-500.00")
        session.add(goal)
        await session.flush()


@pytest.mark.parametrize("total_limit", ["0", "-5.00"])
async def test_budget_given_non_positive_total_limit_will_reject(
    total_limit: str,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        await _flush_expecting_integrity_error(
            session, _budget(user_id, total_limit), "ck_finance_budget_total_limit_positive"
        )


async def test_budget_given_null_or_positive_total_limit_will_accept(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        session.add_all([_budget(user_id, None), _budget(user_id, "0.01")])
        await session.flush()


@pytest.mark.parametrize(("limit", "accepted"), [("0", False), ("-1.00", False), ("0.01", True)])
async def test_budget_item_given_limit_amount_will_enforce_positive(
    limit: str,
    accepted: bool,
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        budget = _budget(user_id, None)
        category = FinanceCategory(user_id=user_id, name="餐飲", category_type="expense", client_uuid=uuid4())
        session.add_all([budget, category])
        await session.flush()
        item = FinanceBudgetItem(budget_id=budget.id, category_id=category.id, limit_amount=Decimal(limit))
        if accepted:
            session.add(item)
            await session.flush()
        else:
            await _flush_expecting_integrity_error(session, item, "ck_finance_budget_item_limit_positive")


async def test_transaction_given_transfer_to_same_account_will_reject(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        account = await _account(session, user_id)
        await _flush_expecting_integrity_error(
            session,
            _transaction(user_id, account.id, account.id),
            "ck_finance_transaction_transfer_distinct_account",
        )


async def test_transaction_given_other_account_or_null_transfer_target_will_accept(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        source = await _account(session, user_id)
        target = await _account(session, user_id)
        session.add_all([_transaction(user_id, source.id, target.id), _transaction(user_id, source.id, None)])
        await session.flush()


async def test_account_given_parent_is_self_will_reject(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        account = await _account(session, user_id)
        # raw execute 失敗不會自動回滾 savepoint，pytest.raises 須包在 begin_nested 外層，讓 savepoint 正確 ROLLBACK
        with pytest.raises(IntegrityError, match="ck_finance_account_parent_not_self"):
            async with session.begin_nested():
                await session.execute(
                    update(FinanceAccount).where(FinanceAccount.id == account.id).values(parent_id=account.id)
                )


async def test_account_given_other_parent_or_null_parent_will_accept(
    api_user_factory: ApiUserFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    user_id = (await api_user_factory.create()).user_id
    async with transactional_session_factory() as session:
        parent = await _account(session, user_id)
        child = await _account(session, user_id)
        await session.execute(update(FinanceAccount).where(FinanceAccount.id == child.id).values(parent_id=parent.id))
