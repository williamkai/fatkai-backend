# tests/services/test_finance_account_service.py
"""FinanceAccountService 單元測試。"""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import BusinessError, NotFoundError
from app.features.finance.repositories import FinanceAccountRepository, FinanceCreditCardSettingsRepository
from app.features.finance.schemas.account_schema import AccountCreate, CreditCardSettingsCreate
from app.features.finance.services.finance_account_service import FinanceAccountService
from app.shared.constants import FinanceAccountNature, FinanceAccountType


def _svc(
    mock_db: AsyncMock, account_repo: AsyncMock, cc_settings_repo: AsyncMock | None = None
) -> FinanceAccountService:
    if cc_settings_repo is None:
        cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    return FinanceAccountService(mock_db, account_repo, cc_settings_repo)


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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_foreign_default_payment_account_will_raise_not_found(
    mock_db: AsyncMock,
) -> None:
    """M-04：建立信用卡時 default_payment_account_id 須為本人帳戶。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    now = datetime.now(UTC)
    created = SimpleNamespace(
        id=10,
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        account_nature=FinanceAccountNature.LIABILITY.value,
        currency="TWD",
        initial_balance=Decimal("0"),
        current_balance=Decimal("0"),
        note=None,
        credit_card_settings=None,
        created_at=now,
        updated_at=now,
    )
    account_repo.create = AsyncMock(return_value=created)
    account_repo.get_by_user_and_id = AsyncMock(return_value=None)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)

    svc = _svc(mock_db, account_repo, cc_settings_repo)
    obj_in = AccountCreate(
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        initial_balance=Decimal("0"),
        credit_card_settings=CreditCardSettingsCreate(default_payment_account_id=99),
    )

    with pytest.raises(NotFoundError, match="找不到預設繳款帳戶"):
        await svc.create_account(user_id=1, obj_in=obj_in)

    cc_settings_repo.upsert_by_account_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_self_default_payment_account_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """M-04：預設繳款帳戶不可指向信用卡本身。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    now = datetime.now(UTC)
    created = SimpleNamespace(
        id=10,
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        account_nature=FinanceAccountNature.LIABILITY.value,
        currency="TWD",
        initial_balance=Decimal("0"),
        current_balance=Decimal("0"),
        note=None,
        credit_card_settings=None,
        created_at=now,
        updated_at=now,
    )
    account_repo.create = AsyncMock(return_value=created)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)

    svc = _svc(mock_db, account_repo, cc_settings_repo)
    obj_in = AccountCreate(
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        initial_balance=Decimal("0"),
        credit_card_settings=CreditCardSettingsCreate(default_payment_account_id=10),
    )

    with pytest.raises(BusinessError, match="預設繳款帳戶不可為信用卡本身"):
        await svc.create_account(user_id=1, obj_in=obj_in)

    cc_settings_repo.upsert_by_account_id.assert_not_called()
