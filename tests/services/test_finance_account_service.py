# tests/services/test_finance_account_service.py
"""FinanceAccountService 單元測試。"""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceCreditCardSettingsRepository,
    FinanceGoalRepository,
)
from app.features.finance.schemas.account_schema import AccountCreate, AccountUpdate, CreditCardSettingsCreate
from app.features.finance.services.finance_account_service import FinanceAccountService
from app.shared.constants import FinanceAccountNature, FinanceAccountType
from tests.support.sqlalchemy_stubs import stub_begin_nested


def _account_ns(**overrides: object) -> SimpleNamespace:
    now = datetime.now(UTC)
    base = {
        "id": 1,
        "client_uuid": "11111111-1111-1111-1111-111111111111",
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
        "deleted_at": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _mock_read_helpers(account_repo: AsyncMock) -> None:
    account_repo.list_children_by_parent_ids = AsyncMock(return_value={})
    account_repo.parent_ids_with_children = AsyncMock(return_value=frozenset())
    account_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)


def _svc(
    mock_db: AsyncMock,
    account_repo: AsyncMock,
    cc_settings_repo: AsyncMock | None = None,
    goal_repo: AsyncMock | None = None,
) -> FinanceAccountService:
    _mock_read_helpers(account_repo)
    stub_begin_nested(mock_db)
    if cc_settings_repo is None:
        cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    if goal_repo is None:
        goal_repo = AsyncMock(spec=FinanceGoalRepository)
        goal_repo.exists_non_archived_for_linked_account = AsyncMock(return_value=False)
    return FinanceAccountService(mock_db, account_repo, cc_settings_repo, goal_repo)


def _account_create(**data: object) -> AccountCreate:
    return AccountCreate.model_validate(data)


def _account_update(**data: object) -> AccountUpdate:
    return AccountUpdate.model_validate(data)


def _credit_card_settings(**data: object) -> CreditCardSettingsCreate:
    return CreditCardSettingsCreate.model_validate(data)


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
    account_repo.get_by_user_and_id = account_repo.get_by_user_and_id_including_archived = AsyncMock(
        return_value=created
    )

    svc = _svc(mock_db, account_repo)
    obj_in = _account_create(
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
async def test_create_child_given_parent_has_non_archived_goal_will_raise_business_error(mock_db: AsyncMock) -> None:
    """有未封存 Goal 的 Account 必須維持 Leaf，且驗證期間鎖定 parent row。"""
    parent = _account_ns(
        id=7,
        account_type=FinanceAccountType.BANK.value,
        account_nature=FinanceAccountNature.ASSET.value,
    )
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=parent)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    goal_repo.exists_non_archived_for_linked_account = AsyncMock(return_value=True)
    svc = _svc(mock_db, account_repo, goal_repo=goal_repo)

    with pytest.raises(BusinessError, match="已有未封存的財務目標"):
        await svc.create_account(
            user_id=1,
            obj_in=_account_create(
                name="違規子帳",
                account_type=FinanceAccountType.BANK.value,
                initial_balance=Decimal("0"),
                parent_id=7,
            ),
        )

    account_repo.get_by_user_and_id_for_update.assert_awaited_once_with(1, 7)
    goal_repo.exists_non_archived_for_linked_account.assert_awaited_once_with(1, 7)
    account_repo.create.assert_not_called()
    mock_db.commit.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_account_closeable_given_related_accounts_will_lock_complete_graph(mock_db: AsyncMock) -> None:
    """Account close先鎖closing／parent／transfer target，再檢查children。"""
    closing = _account_ns(id=9, account_type=FinanceAccountType.BANK.value)
    related = _account_ns(id=3, account_type=FinanceAccountType.BANK.value)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={3: related, 9: closing})
    account_repo.count_active_children = AsyncMock(return_value=0)
    service = _svc(mock_db, account_repo)

    result = await service._assert_account_closeable(user_id=2, account_id=9, related_account_ids=[3])

    assert result is closing
    account_repo.lock_accounts_for_update_ordered.assert_awaited_once_with(2, [9, 3])
    account_repo.count_active_children.assert_awaited_once_with(2, 9)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reactivate_account_given_archived_parent_will_raise_conflict(mock_db: AsyncMock) -> None:
    child = _account_ns(id=9, parent_id=3, deleted_at=datetime.now(UTC))
    parent = _account_ns(id=3, deleted_at=datetime.now(UTC))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id_including_archived = AsyncMock(return_value=child)
    account_repo.lock_accounts_including_archived_for_update_ordered = AsyncMock(return_value={3: parent, 9: child})
    service = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="先重新啟用此帳戶的父帳戶"):
        await service.reactivate_account(user_id=2, account_id=9)

    account_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_reactivate_account_given_parent_bound_to_goal_will_raise_conflict(mock_db: AsyncMock) -> None:
    """子帳封存後父帳綁了 Goal，重新啟用子帳會讓 Goal 綁在容器帳戶上，必須拒絕且維持封存。"""
    child = _account_ns(id=9, parent_id=3, deleted_at=datetime.now(UTC))
    parent = _account_ns(id=3)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id_including_archived = AsyncMock(return_value=child)
    account_repo.lock_accounts_including_archived_for_update_ordered = AsyncMock(return_value={3: parent, 9: child})
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    goal_repo.exists_non_archived_for_linked_account = AsyncMock(return_value=True)
    service = _svc(mock_db, account_repo, goal_repo=goal_repo)

    with pytest.raises(ConflictError, match="父帳戶已有未封存的財務目標"):
        await service.reactivate_account(user_id=2, account_id=9)

    goal_repo.exists_non_archived_for_linked_account.assert_awaited_once_with(2, 3)
    account_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_foreign_default_payment_account_will_raise_not_found(
    mock_db: AsyncMock,
) -> None:
    """建立信用卡時 default_payment_account_id 須為本人帳戶。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    created = _account_ns(id=10, initial_balance=Decimal("0"), current_balance=Decimal("0"))
    account_repo.create = AsyncMock(return_value=created)
    account_repo.get_by_user_and_id = AsyncMock(return_value=None)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)

    svc = _svc(mock_db, account_repo, cc_settings_repo)
    obj_in = _account_create(
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        initial_balance=Decimal("0"),
        credit_card_settings=_credit_card_settings(default_payment_account_id=99),
    )

    with pytest.raises(NotFoundError, match="找不到該帳戶"):
        await svc.create_account(user_id=1, obj_in=obj_in)

    # 預設繳款帳戶 owner 預檢在第一筆寫入前：無效請求不得建立 Account
    account_repo.create.assert_not_called()
    cc_settings_repo.upsert_by_account_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_self_default_payment_account_will_raise_business_error_without_write(
    mock_db: AsyncMock,
) -> None:
    """預設繳款帳戶不可指向信用卡本身；預檢失敗時不得先寫入 Account。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    card = _account_ns(id=10, name="測試卡", account_type=FinanceAccountType.CREDIT_CARD.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=card)
    account_repo.name_exists = AsyncMock(return_value=False)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    svc = _svc(mock_db, account_repo, cc_settings_repo)

    with pytest.raises(BusinessError, match="預設繳款帳戶不可為信用卡本身"):
        await svc.update_account(
            user_id=1,
            account_id=10,
            obj_in=_account_update(name="新名稱", credit_card_settings={"default_payment_account_id": 10}),
        )

    account_repo.update.assert_not_called()
    cc_settings_repo.upsert_by_account_id.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_foreign_default_payment_account_will_raise_not_found_without_write(
    mock_db: AsyncMock,
) -> None:
    """預設繳款帳戶不屬於本人（查無）時 404，且 account_repo.update 未被呼叫。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    card = _account_ns(id=10, name="測試卡", account_type=FinanceAccountType.CREDIT_CARD.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=card)
    account_repo.get_by_user_and_id = AsyncMock(return_value=None)
    account_repo.name_exists = AsyncMock(return_value=False)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    svc = _svc(mock_db, account_repo, cc_settings_repo)

    with pytest.raises(NotFoundError, match="找不到該帳戶"):
        await svc.update_account(
            user_id=1,
            account_id=10,
            obj_in=_account_update(name="新名稱", credit_card_settings={"default_payment_account_id": 99}),
        )

    account_repo.update.assert_not_called()
    cc_settings_repo.upsert_by_account_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_account：併發 INSERT UNIQUE 衝突時拋 ConflictError。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    account_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="已有名稱為"):
        await svc.create_account(
            user_id=1,
            obj_in=_account_create(
                name="重複帳戶",
                account_type=FinanceAccountType.CASH.value,
                initial_balance=Decimal("0"),
            ),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_integrity_error_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_account：併發改名 UNIQUE 衝突時拋 ConflictError。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_account_ns(id=10, name="A"))
    account_repo.name_exists = AsyncMock(return_value=False)
    account_repo.update = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="已有名稱為"):
        await svc.update_account(user_id=1, account_id=10, obj_in=_account_update(name="B"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_archived_account_will_raise_not_found(mock_db: AsyncMock) -> None:
    """update_account：帳戶已封存（含並行 Close 勝出的情況）時，locked active-only 查詢應直接找不到 row 並回 404，
    不可繼續寫入 archive row。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=None)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(NotFoundError, match="找不到該帳戶"):
        await svc.update_account(user_id=1, account_id=10, obj_in=_account_update(name="B"))

    account_repo.update.assert_not_awaited()


@pytest.mark.unit
def test_account_create_given_non_credit_card_with_settings_will_raise_validation_error() -> None:
    """非信用卡附帶 credit_card_settings 時 schema 拒絕。"""
    with pytest.raises(ValidationError, match="僅信用卡帳戶可提供 credit_card_settings"):
        _account_create(
            name="玉山銀行",
            account_type=FinanceAccountType.BANK.value,
            initial_balance=Decimal("0"),
            credit_card_settings=_credit_card_settings(credit_limit=Decimal("50000")),
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_non_credit_card_settings_bypass_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """繞過 schema 時 service 仍拒絕非信用卡 + settings。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    svc = _svc(mock_db, account_repo, cc_settings_repo)

    obj_in = AccountCreate.model_construct(
        name="玉山銀行",
        account_type=FinanceAccountType.BANK,
        account_nature=FinanceAccountNature.ASSET,
        currency="TWD",
        initial_balance=Decimal("0"),
        note=None,
        parent_id=None,
        credit_card_settings=_credit_card_settings(credit_limit=Decimal("50000")),
        client_uuid=None,
    )

    with pytest.raises(BusinessError, match="僅信用卡帳戶可提供 credit_card_settings"):
        await svc.create_account(user_id=1, obj_in=obj_in)

    account_repo.create.assert_not_called()
    cc_settings_repo.upsert_by_account_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_credit_card_with_settings_will_upsert(
    mock_db: AsyncMock,
) -> None:
    """信用卡附帶 settings 時仍可建立並 upsert。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    created = _account_ns(id=10, initial_balance=Decimal("0"), current_balance=Decimal("0"))
    account_repo.create = AsyncMock(return_value=created)
    account_repo.get_by_user_and_id = account_repo.get_by_user_and_id_including_archived = AsyncMock(
        return_value=created
    )
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)

    svc = _svc(mock_db, account_repo, cc_settings_repo)
    obj_in = _account_create(
        name="測試卡",
        account_type=FinanceAccountType.CREDIT_CARD.value,
        initial_balance=Decimal("0"),
        credit_card_settings=_credit_card_settings(credit_limit=Decimal("50000")),
    )
    await svc.create_account(user_id=1, obj_in=obj_in)

    cc_settings_repo.upsert_by_account_id.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_refetch_returns_none_will_not_commit(mock_db: AsyncMock) -> None:
    """write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=False)
    created = _account_ns(id=10, initial_balance=Decimal("0"), current_balance=Decimal("0"))
    account_repo.create = AsyncMock(return_value=created)
    account_repo.get_by_user_and_id = account_repo.get_by_user_and_id_including_archived = AsyncMock(return_value=None)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(NotFoundError, match="找不到該帳戶"):
        await svc.create_account(
            user_id=1,
            obj_in=_account_create(
                name="測試帳戶",
                account_type=FinanceAccountType.CASH.value,
                initial_balance=Decimal("0"),
            ),
        )

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_refetch_returns_none_will_not_commit(mock_db: AsyncMock) -> None:
    """write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_account_ns(id=10, name="A"))
    account_repo.name_exists = AsyncMock(return_value=False)
    account_repo.get_by_user_and_id_including_archived = AsyncMock(return_value=None)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(NotFoundError, match="找不到該帳戶"):
        await svc.update_account(user_id=1, account_id=10, obj_in=_account_update(name="B"))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_non_credit_card_with_settings_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """非信用卡帳戶更新時不得寫入 credit_card_settings。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    bank = _account_ns(
        id=10,
        name="銀行",
        account_type=FinanceAccountType.BANK.value,
        account_nature=FinanceAccountNature.ASSET.value,
    )
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=bank)
    account_repo.name_exists = AsyncMock(return_value=False)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    svc = _svc(mock_db, account_repo, cc_settings_repo)

    with pytest.raises(BusinessError, match="僅信用卡帳戶可提供 credit_card_settings"):
        await svc.update_account(
            user_id=1,
            account_id=10,
            obj_in=_account_update(
                credit_card_settings=_credit_card_settings(credit_limit=Decimal("30000")),
            ),
        )

    account_repo.update.assert_not_called()
    cc_settings_repo.upsert_by_account_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_credit_card_settings_only_will_touch_updated_at(mock_db: AsyncMock) -> None:
    """只傳 credit_card_settings（無其他欄位變更）時 update_data 會是空字典；必須明確灌 updated_at，
    否則之後接上 /sync，只改信用卡設定這種變化其他裝置永遠偵測不到。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = _account_ns(id=10, name="測試卡", account_type=FinanceAccountType.CREDIT_CARD.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=account)
    account_repo.get_by_user_and_id_including_archived = AsyncMock(return_value=account)
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    svc = _svc(mock_db, account_repo, cc_settings_repo)

    await svc.update_account(
        user_id=1,
        account_id=10,
        obj_in=_account_update(credit_card_settings=_credit_card_settings(credit_limit=Decimal("50000"))),
    )

    account_repo.update.assert_awaited_once()
    call_args = account_repo.update.await_args
    assert call_args is not None
    assert call_args.args[0] == 10
    assert set(call_args.args[1].keys()) == {"updated_at"}
    cc_settings_repo.upsert_by_account_id.assert_awaited_once()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_account_reads_given_concurrent_reads_will_use_single_query_without_cross_select_skew(
    mock_db: AsyncMock,
) -> None:
    """list_account_reads只能對parent／children做單一query，
    不得再對children另外發查詢，避免並行寫入夾在兩次SELECT之間組出不存在的family_balance。"""
    parent = _account_ns(id=1, name="銀行", initial_balance=Decimal("100"), current_balance=Decimal("100"))
    child = _account_ns(id=2, name="子帳", parent_id=1, initial_balance=Decimal("0"), current_balance=Decimal("40"))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.list_by_user = AsyncMock(return_value=[parent, child])
    cc_settings_repo = AsyncMock(spec=FinanceCreditCardSettingsRepository)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    svc = FinanceAccountService(mock_db, account_repo, cc_settings_repo, goal_repo)

    reads = await svc.list_account_reads(user_id=1)

    by_id = {r.id: r for r in reads}
    assert by_id[1].family_balance == Decimal("140")
    assert by_id[1].is_leaf is False
    assert by_id[2].family_balance == Decimal("40")
    assert by_id[2].is_leaf is True
    account_repo.list_children_by_parent_ids.assert_not_called()
    account_repo.parent_ids_with_children.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_client_uuid_created_while_waiting_parent_lock_will_return_existing(
    mock_db: AsyncMock,
) -> None:
    """取得父帳 row lock 後重查 client_uuid：等鎖期間已被同 key 請求建立 → 回既有資源，不誤判名稱重複。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    parent = _account_ns(
        id=5,
        account_type=FinanceAccountType.BANK.value,
        account_nature=FinanceAccountNature.ASSET.value,
    )
    existing = _account_ns(id=11, name="子帳", parent_id=5, account_type=FinanceAccountType.BANK.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=parent)
    account_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, account_repo)
    # 第一次（取鎖前）落空，第二次（取鎖後）命中
    account_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, existing])

    result = await svc._create_account_uncommitted(
        1,
        _account_create(
            name="子帳",
            account_type=FinanceAccountType.BANK.value,
            initial_balance=Decimal("0"),
            parent_id=5,
        ),
    )

    assert result is existing
    account_repo.name_exists.assert_not_called()
    account_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_account_given_name_precheck_hit_will_raise_conflict(mock_db: AsyncMock) -> None:
    """create_account：名稱預檢命中時回 409 ConflictError，且不寫入。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="已有名稱為"):
        await svc.create_account(
            user_id=1,
            obj_in=_account_create(
                name="重複帳戶",
                account_type=FinanceAccountType.CASH.value,
                initial_balance=Decimal("0"),
            ),
        )

    account_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_account_given_name_precheck_hit_will_raise_conflict(mock_db: AsyncMock) -> None:
    """update_account：改名預檢命中時回 409 ConflictError，且不寫入。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=_account_ns(id=10, name="A"))
    account_repo.name_exists = AsyncMock(return_value=True)
    svc = _svc(mock_db, account_repo)

    with pytest.raises(ConflictError, match="已有名稱為"):
        await svc.update_account(user_id=1, account_id=10, obj_in=_account_update(name="B"))

    account_repo.update.assert_not_awaited()
