"""Finance 並行寫入的真實鎖行為（S7）：以已提交資料與多條獨立 DB 連線驗證冪等與鎖順序。

transactional harness 的 request Session 共用同一條連線，無法製造真正的鎖等待；這裡比照
Chat 首次加入的併發案例，每個並行任務各自開 Session，確認 FOR UPDATE 升冪鎖定不會死結、
同一 client_uuid 不會重複套用餘額、關帳與交易並行時總額守恆。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import AsyncSessionLocal
from app.features.finance.models import FinanceAccount, FinanceTransaction
from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceCategoryRepository,
    FinanceCreditCardSettingsRepository,
    FinanceGoalRepository,
    FinanceTransactionRepository,
)
from app.features.finance.schemas.account_schema import AccountClose, AccountCreate
from app.features.finance.schemas.transaction_schema import TransactionCreate
from app.features.finance.services import FinanceAccountService, FinanceGoalService, FinanceTransactionService
from app.features.finance.use_cases.close_finance_account_use_case import CloseFinanceAccountUseCase
from app.features.user.models import User
from app.shared.constants import FinanceAccountType, FinanceTransactionType
from app.utils.date_utils import now_utc
from tests.utility.factory import ApiUserFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


class _Ledger(NamedTuple):
    user_id: int
    account_a: int
    account_b: int


def _transaction_service(session: AsyncSession) -> FinanceTransactionService:
    return FinanceTransactionService(
        session,
        FinanceTransactionRepository(session),
        FinanceAccountRepository(session),
        FinanceCategoryRepository(session),
        FinanceGoalRepository(session),
    )


def _account_service(session: AsyncSession) -> FinanceAccountService:
    return FinanceAccountService(
        session,
        FinanceAccountRepository(session),
        FinanceCreditCardSettingsRepository(session),
        FinanceGoalRepository(session),
    )


def _transfer(*, source: int, target: int, amount: str, client_uuid: UUID | None = None) -> TransactionCreate:
    return TransactionCreate(
        account_id=source,
        category_id=None,
        transfer_account_id=target,
        transaction_type=FinanceTransactionType.TRANSFER,
        amount=Decimal(amount),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
        client_uuid=client_uuid or uuid4(),
    )


async def _create_cash_account(session: AsyncSession, user_id: int, name: str) -> int:
    created = await _account_service(session).create_account(
        user_id,
        AccountCreate(
            name=name,
            account_type=FinanceAccountType.CASH,
            initial_balance=Decimal("1000.00"),
            note=None,
            parent_id=None,
            credit_card_settings=None,
        ),
    )
    return created.id


@pytest_asyncio.fixture(loop_scope="session")
async def ledger(transactional_app: FastAPI) -> AsyncIterator[_Ledger]:
    """已提交的使用者與兩個各 1000 元的現金帳戶；結束時按 User 清除。"""
    user = await ApiUserFactory(AsyncSessionLocal).create()
    try:
        async with AsyncSessionLocal() as session:
            account_a = await _create_cash_account(session, user.user_id, "帳戶A")
        async with AsyncSessionLocal() as session:
            account_b = await _create_cash_account(session, user.user_id, "帳戶B")
        yield _Ledger(user.user_id, account_a, account_b)
    finally:
        async with AsyncSessionLocal.begin() as session:
            await session.execute(delete(FinanceTransaction).where(FinanceTransaction.user_id == user.user_id))
            await session.execute(delete(FinanceAccount).where(FinanceAccount.user_id == user.user_id))
            await session.execute(delete(User).where(User.id == user.user_id))


async def _create_transfer(user_id: int, payload: TransactionCreate) -> None:
    async with AsyncSessionLocal() as session:
        await _transaction_service(session).create_transaction(user_id, payload)


async def _balances(ledger: _Ledger) -> tuple[Decimal, Decimal]:
    async with AsyncSessionLocal() as session:
        rows = await session.execute(
            select(FinanceAccount.id, FinanceAccount.current_balance).where(
                FinanceAccount.id.in_([ledger.account_a, ledger.account_b])
            )
        )
        by_id = {row.id: Decimal(row.current_balance) for row in rows}
    return by_id[ledger.account_a], by_id[ledger.account_b]


async def _transaction_count(user_id: int) -> int:
    async with AsyncSessionLocal() as session:
        return int(
            await session.scalar(select(func.count(FinanceTransaction.id)).where(FinanceTransaction.user_id == user_id))
            or 0
        )


async def test_create_transaction_given_same_client_uuid_in_parallel_will_apply_balance_once(
    ledger: _Ledger,
) -> None:
    """同一 client_uuid 並行重送：只建立一筆交易，餘額只套用一次。"""
    payload = _transfer(source=ledger.account_a, target=ledger.account_b, amount="100.00", client_uuid=uuid4())

    async with asyncio.timeout(15), asyncio.TaskGroup() as group:
        for _ in range(2):
            group.create_task(_create_transfer(ledger.user_id, payload))

    assert await _transaction_count(ledger.user_id) == 1
    assert await _balances(ledger) == (Decimal("900"), Decimal("1100"))


async def test_create_transaction_given_opposite_transfers_in_parallel_will_not_deadlock(
    ledger: _Ledger,
) -> None:
    """A→B 與 B→A 並行：帳戶一律升冪鎖定，兩筆都成功、不死結，餘額為兩筆淨額。"""
    forward = _transfer(source=ledger.account_a, target=ledger.account_b, amount="100.00")
    backward = _transfer(source=ledger.account_b, target=ledger.account_a, amount="40.00")

    async with asyncio.timeout(15), asyncio.TaskGroup() as group:
        for _ in range(5):
            group.create_task(_create_transfer(ledger.user_id, forward.model_copy(update={"client_uuid": uuid4()})))
            group.create_task(_create_transfer(ledger.user_id, backward.model_copy(update={"client_uuid": uuid4()})))

    assert await _transaction_count(ledger.user_id) == 10
    assert await _balances(ledger) == (Decimal("1000") - 5 * 100 + 5 * 40, Decimal("1000") + 5 * 100 - 5 * 40)


async def test_close_account_given_parallel_transfer_will_conserve_total_balance(ledger: _Ledger) -> None:
    """封存 A（餘額轉入 B）與 A→B 轉帳並行：不死結，兩種序列化結果下總額皆為 2000 且 A 已封存。"""

    async def close_a() -> None:
        async with AsyncSessionLocal() as session:
            account_service = _account_service(session)
            transaction_service = _transaction_service(session)
            goal_service = FinanceGoalService(
                session, FinanceGoalRepository(session), FinanceAccountRepository(session)
            )
            use_case = CloseFinanceAccountUseCase(session, account_service, transaction_service, goal_service)
            await use_case.execute(
                ledger.user_id, ledger.account_a, AccountClose(transfer_to_account_id=ledger.account_b)
            )

    async def transfer_a_to_b() -> None:
        try:
            await _create_transfer(
                ledger.user_id, _transfer(source=ledger.account_a, target=ledger.account_b, amount="100.00")
            )
        except Exception as error:  # 先封存者勝出時，轉帳會因帳戶已封存而被擋下，這是預期的序列化結果
            assert type(error).__name__ in {"FinanceAccountArchivedError", "NotFoundError"}, repr(error)

    async with asyncio.timeout(15), asyncio.TaskGroup() as group:
        group.create_task(close_a())
        group.create_task(transfer_a_to_b())

    async with AsyncSessionLocal() as session:
        total = await session.scalar(
            select(func.sum(FinanceAccount.current_balance)).where(
                FinanceAccount.id.in_([ledger.account_a, ledger.account_b])
            )
        )
        archived_a = await session.scalar(
            select(FinanceAccount.deleted_at).where(FinanceAccount.id == ledger.account_a)
        )
    assert Decimal(total or 0) == Decimal("2000")
    assert archived_a is not None
