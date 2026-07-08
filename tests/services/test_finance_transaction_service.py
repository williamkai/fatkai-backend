# tests/services/test_finance_transaction_service.py
"""FinanceTransactionService 單元測試（負債帳戶餘額方向）。"""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import BusinessError
from app.features.finance.repositories import FinanceAccountRepository
from app.features.finance.services.finance_transaction_service import FinanceTransactionService
from app.shared.constants import FinanceAccountNature


def _account(
    *,
    account_id: int = 1,
    nature: str = FinanceAccountNature.ASSET.value,
    balance: Decimal = Decimal("1000"),
    parent_id: int | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=account_id,
        account_nature=nature,
        current_balance=balance,
        parent_id=parent_id,
    )


def _svc(account_repo: AsyncMock) -> FinanceTransactionService:
    return FinanceTransactionService(
        AsyncMock(),
        AsyncMock(),
        account_repo,
        AsyncMock(),
        AsyncMock(),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delta_balance_given_liability_expense_delta_will_increase_debt() -> None:
    """負債帳戶 expense 的 raw delta 為負時，欠款應增加。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    cc = _account(nature=FinanceAccountNature.LIABILITY.value, balance=Decimal("1000"))
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=cc)
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    await svc._delta_balance(1, 1, Decimal("-500"))

    assert account_repo.update_instance.call_args[0][1]["current_balance"] == Decimal("1500")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delta_balance_given_liability_transfer_in_delta_will_reduce_debt() -> None:
    """轉帳至信用卡（繳款）的 raw delta 為正時，欠款應減少。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    cc = _account(nature=FinanceAccountNature.LIABILITY.value, balance=Decimal("3000"))
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=cc)
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    await svc._delta_balance(1, 2, Decimal("500"))

    assert account_repo.update_instance.call_args[0][1]["current_balance"] == Decimal("2500")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delta_balance_given_asset_expense_delta_will_decrease_balance() -> None:
    """資產帳戶 expense 的 raw delta 為負時，餘額應減少。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    bank = _account(nature=FinanceAccountNature.ASSET.value, balance=Decimal("1000"))
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=bank)
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    await svc._delta_balance(1, 1, Decimal("-200"))

    assert account_repo.update_instance.call_args[0][1]["current_balance"] == Decimal("800")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delta_balance_given_liability_overpay_will_raise_business_error() -> None:
    """繳款超過欠款時應拒絕，不更新餘額。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    cc = _account(nature=FinanceAccountNature.LIABILITY.value, balance=Decimal("1000"))
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=cc)
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    with pytest.raises(BusinessError, match="欠款低於零"):
        await svc._delta_balance(1, 1, Decimal("1500"))

    account_repo.update_instance.assert_not_called()


@pytest.mark.unit
def test_assert_category_matches_transaction_given_mismatch_will_raise() -> None:
    """M-03：交易類型與分類類型不符應拒絕。"""
    with pytest.raises(BusinessError, match="expense 交易必須使用 expense 分類"):
        FinanceTransactionService._assert_category_matches_transaction("expense", "income")


@pytest.mark.unit
def test_assert_category_matches_transaction_given_match_will_pass() -> None:
    """M-03：對應 category_type 不拋錯。"""
    FinanceTransactionService._assert_category_matches_transaction("income", "income")
