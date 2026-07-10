# tests/services/test_finance_account_service.py
"""FinanceAccountService 單元測試。"""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.repositories import FinanceAccountRepository, FinanceCreditCardSettingsRepository
from app.features.finance.schemas.account_schema import AccountCreate, AccountUpdate, CreditCardSettingsCreate
from app.features.finance.services.finance_account_service import FinanceAccountService
from app.shared.constants import FinanceAccountNature, FinanceAccountType


def _account_ns(**overrides: object) -> SimpleNamespace:
    now = datetime.now(UTC)
    base = {
        "id": 1,
        "name": "測試卡",
        "account_type": FinanceAccountType.CREDIT_CARD.value,
        "account_nature": FinanceAccountNature.LIABILITY.value,
        "currency": "TWD",
        "initial_balance": Decimal("1000"),
        "current_balance": Decimal("1000"),
        "note": None,
        "credit_card_settings": None,
        "parent_id": None,
        "created_at": now,
        "updated_at": now,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _mock_read_helpers(account_repo: AsyncMock) -> None:
    account_repo.list_children_by_parent_ids = AsyncMock(return_value={})
    account_repo.parent_ids_with_children = AsyncMock(return_value=frozenset())


def _svc(
    mock_db: AsyncMock, account_repo: AsyncMock, cc_settings_repo: AsyncMock | None = None
) -> FinanceAccountService:
    _mock_read_helpers(account_repo)
    if cc_settings_repo is None:
        cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    return FinanceAccountService(mock_db, account_repo, cc_settings_repo)


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_credit_card_will_force_liability_nature(mock_db: AsyncMock) -> None:
    """建立信用卡時後端強制 account_nature=liability。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    created = _account_ns()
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
    created = _account_ns(id=10, initial_balance=Decimal("0"), current_balance=Decimal("0"))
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

    with pytest.raises(NotFoundError, match="找不到帳戶"):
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
    created = _account_ns(id=10, initial_balance=Decimal("0"), current_balance=Decimal("0"))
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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_account：併發 INSERT UNIQUE 衝突時拋 ConflictError（M-R3-04）。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    account_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="已有名稱為"):
        await svc.create_account(
            user_id=1,
            obj_in=AccountCreate(
                name="重複帳戶",
                account_type=FinanceAccountType.CASH.value,
                initial_balance=Decimal("0"),
            ),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_account：併發改名 UNIQUE 衝突時拋 ConflictError（M-R3-04）。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id = AsyncMock(return_value=_account_ns(id=10, name="A"))
    account_repo.name_exists = AsyncMock(return_value=False)
    account_repo.update = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="已有名稱為"):
        await svc.update_account(user_id=1, account_id=10, obj_in=AccountUpdate(name="B"))
