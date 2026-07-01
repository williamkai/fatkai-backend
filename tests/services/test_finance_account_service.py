# tests/services/test_finance_account_service.py
"""FinanceAccountService 單元測試。"""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.finance.repositories import FinanceAccountRepository
from app.features.finance.schemas.account_schema import AccountCreate
from app.features.finance.services.finance_account_service import FinanceAccountService
from app.shared.constants import FinanceAccountNature, FinanceAccountType


def _svc(mock_db: AsyncMock, account_repo: AsyncMock) -> FinanceAccountService:
    return FinanceAccountService(mock_db, account_repo)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_credit_card_will_force_liability_nature(mock_db: AsyncMock) -> None:
    """建立信用卡時後端強制 account_nature=liability。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    now = datetime.now(UTC)
    created = SimpleNamespace(
        id=1,
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        account_nature=FinanceAccountNature.LIABILITY.value,
        currency="TWD",
        initial_balance=Decimal("1000"),
        current_balance=Decimal("1000"),
        note=None,
        credit_card_settings=None,
        created_at=now,
        updated_at=now,
    )
    account_repo.create = AsyncMock(return_value=created)
    account_repo.get_by_user_and_id = AsyncMock(return_value=created)

    svc = _svc(mock_db, account_repo)
    obj_in = AccountCreate(
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        account_nature=FinanceAccountNature.ASSET.value,
        initial_balance=Decimal("1000"),
        note=None,
        credit_card_settings=None,
    )
    result = await svc.create_account(user_id=1, obj_in=obj_in)

    create_data = account_repo.create.call_args[0][0]
    assert create_data["account_nature"] == FinanceAccountNature.LIABILITY.value
    assert result.account_nature == FinanceAccountNature.LIABILITY.value
