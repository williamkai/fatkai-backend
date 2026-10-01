# tests/services/test_finance_transaction_service.py
"""FinanceTransactionService 單元測試（負債帳戶餘額方向）。"""

from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.finance.models import FinanceAccount, FinanceTransaction
from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceCategoryRepository,
    FinanceTransactionRepository,
)
from app.features.finance.schemas.transaction_schema import TransactionCreate, TransactionUpdate
from app.features.finance.services.finance_transaction_service import FinanceTransactionService
from app.shared.constants import FinanceAccountNature, FinanceCategoryType, FinanceTransactionType
from app.utils.date_utils import now_utc


def _raise_db_category_fk_violation(*_args: object, **_kwargs: object) -> None:
    """模擬 create() 走 ORM flush 時，DB 層 FK 違規被 _save_to_db 包成 DatabaseError。"""
    raise DatabaseError() from IntegrityError("insert or update violates foreign key constraint", {}, Exception())


class _ClientUuidUniqueViolationError(Exception):
    """模擬 asyncpg 回報的 client_uuid 唯一索引違反（附可辨識的 constraint_name）。"""

    constraint_name = "ix_finance_transactions_client_uuid"


def _raise_db_client_uuid_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, _ClientUuidUniqueViolationError("duplicate"))


def _raise_core_update_category_fk_violation(*_args: object, **_kwargs: object) -> None:
    """模擬 update() 走 Core execute() 時，DB 層 FK 違規經 execute_write 包成 DatabaseError（S1）。"""
    raise DatabaseError() from IntegrityError("insert or update violates foreign key constraint", {}, Exception())


def _account(
    *,
    account_id: int = 1,
    user_id: int = 1,
    nature: str = FinanceAccountNature.ASSET.value,
    balance: Decimal = Decimal("1000"),
    parent_id: int | None = None,
) -> FinanceAccount:
    return cast(
        FinanceAccount,
        SimpleNamespace(
            id=account_id,
            user_id=user_id,
            account_nature=nature,
            current_balance=balance,
            parent_id=parent_id,
            currency="TWD",
        ),
    )


def _stub_begin_nested(session: AsyncMock) -> None:
    """模擬 SAVEPOINT，供 _create_transaction_uncommitted 的 begin_nested 路徑使用。"""
    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    session.begin_nested = MagicMock(return_value=nested)


def _svc(
    account_repo: AsyncMock,
    transaction_repo: AsyncMock | None = None,
    category_repo: AsyncMock | None = None,
    mock_db: AsyncMock | None = None,
) -> FinanceTransactionService:
    if transaction_repo is None:
        transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    # 離線同步冪等鍵查詢預設回傳 None（尚無既有資源）；需要測試冪等命中／race 的測試會在呼叫
    # _svc() 之後再覆寫這個 stub。
    transaction_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    if category_repo is None:
        category_repo = AsyncMock()
    session = mock_db if mock_db is not None else AsyncMock()
    _stub_begin_nested(session)
    return FinanceTransactionService(
        session,
        transaction_repo,
        account_repo,
        category_repo,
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
    await svc._apply_stored_deltas({cc.id: svc._cashflow_to_stored(cc, Decimal("-500"))}, {cc.id: cc})

    assert account_repo.update_instance.call_args[0][1]["current_balance"] == Decimal("1500")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_stored_balance_delta_given_numeric_overflow_will_reject_before_update() -> None:
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = _account(balance=Decimal("999999999999.99"))
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=account)
    service = _svc(account_repo)

    with pytest.raises(BusinessError, match="超出可儲存範圍"):
        await service._apply_stored_deltas({account.id: Decimal("0.01")}, {account.id: account})

    account_repo.update_instance.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_transaction_given_category_deleted_during_race_will_raise_not_found() -> None:
    """M-SP2-B01-04：preflight 讀到分類存在後，並行 Category delete 勝出造成 FK 違規；應回 404 而非未翻譯 500。"""
    account = _account(account_id=1, balance=Decimal("1000"))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: account})

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_reference = AsyncMock(return_value=category)

    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.create = AsyncMock(side_effect=_raise_db_category_fk_violation)

    svc = _svc(account_repo, transaction_repo=transaction_repo, category_repo=category_repo)
    obj_in = TransactionCreate(
        account_id=1,
        category_id=5,
        transfer_account_id=None,
        transaction_type=FinanceTransactionType.EXPENSE,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    with pytest.raises(NotFoundError, match="找不到分類"):
        await svc._create_transaction_uncommitted(user_id=1, obj_in=obj_in)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_validate_create_given_category_id_will_lock_category_row_for_update() -> None:
    """FIN-M1 回歸測試：建立交易讀分類必須走 FOR UPDATE 版本，才能跟 delete_category 的
    FOR UPDATE 序列化，避免分類被同時軟刪除卻仍被新交易引用成孤兒資料。"""
    account = _account(account_id=1, balance=Decimal("1000"))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: account})

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_reference = AsyncMock(return_value=category)

    svc = _svc(account_repo, category_repo=category_repo)
    obj_in = TransactionCreate(
        account_id=1,
        category_id=5,
        transfer_account_id=None,
        transaction_type=FinanceTransactionType.EXPENSE,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    await svc._validate_create(user_id=1, obj_in=obj_in)

    category_repo.get_by_user_and_id_for_reference.assert_awaited_once_with(1, 5)
    category_repo.get_by_user_and_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_transaction_given_category_deleted_during_race_will_raise_not_found(
    mock_db: AsyncMock,
) -> None:
    """M-SP2-B01-04：PATCH preflight 讀到分類存在後，並行 Category delete 勝出造成 FK 違規；應回 404。"""
    tx = cast(
        FinanceTransaction,
        SimpleNamespace(
            id=9,
            account_id=1,
            transfer_account_id=None,
            transaction_type=FinanceTransactionType.EXPENSE.value,
            amount=Decimal("100"),
        ),
    )
    account = _account(account_id=1, balance=Decimal("1000"))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: account})

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_reference = AsyncMock(return_value=category)

    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.get_by_user_and_id_for_update = AsyncMock(return_value=tx)
    transaction_repo.update = AsyncMock(side_effect=_raise_core_update_category_fk_violation)

    svc = _svc(account_repo, transaction_repo=transaction_repo, category_repo=category_repo, mock_db=mock_db)

    obj_in = TransactionUpdate.model_validate({"category_id": 5})

    with pytest.raises(NotFoundError, match="找不到分類"):
        await svc.update_transaction(user_id=1, tx_id=9, obj_in=obj_in)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_transaction_given_existing_client_uuid_will_not_reapply_balance(
    mock_db: AsyncMock,
) -> None:
    """離線同步冪等性：重送同一個 client_uuid 必須直接回傳既有交易，絕對不能重新鎖帳戶或重複套用餘額——
    這跟其他 Finance 表的冪等短路不同，這裡多套用一次餘額就是算錯錢，是本次修改最重要的正確性保證。"""
    existing_tx = SimpleNamespace(id=42, account_id=1, transfer_account_id=None)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)

    svc = _svc(account_repo, transaction_repo=transaction_repo, mock_db=mock_db)
    # _svc() 預設把 get_by_user_and_client_uuid 設回 None，這裡要在建立 service 之後覆寫，
    # 才能測到冪等命中分支。
    transaction_repo.get_by_user_and_client_uuid = AsyncMock(return_value=existing_tx)
    obj_in = TransactionCreate(
        account_id=1,
        category_id=5,
        transfer_account_id=None,
        transaction_type=FinanceTransactionType.EXPENSE,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    result = await svc._create_transaction_uncommitted(user_id=1, obj_in=obj_in)

    assert result is existing_tx
    account_repo.lock_accounts_for_update_ordered.assert_not_awaited()
    account_repo.update_instance.assert_not_awaited()
    transaction_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_transaction_given_refetch_returns_none_will_not_commit(mock_db: AsyncMock) -> None:
    """M-SP2-B03-01：write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    account = _account(account_id=1, balance=Decimal("1000"))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: account})
    account_repo.update_instance = AsyncMock()

    category = SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_reference = AsyncMock(return_value=category)

    created_tx = SimpleNamespace(
        id=9,
        account_id=1,
        transfer_account_id=None,
        transaction_type=FinanceTransactionType.EXPENSE.value,
        amount=Decimal("100"),
        deleted_at=None,
    )
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.create = AsyncMock(return_value=created_tx)
    transaction_repo.get_by_user_and_id = AsyncMock(return_value=None)

    svc = _svc(account_repo, transaction_repo=transaction_repo, category_repo=category_repo, mock_db=mock_db)
    obj_in = TransactionCreate(
        account_id=1,
        category_id=5,
        transfer_account_id=None,
        transaction_type=FinanceTransactionType.EXPENSE,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    with pytest.raises(NotFoundError, match="找不到該交易記錄"):
        await svc.create_transaction(user_id=1, obj_in=obj_in)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_transfer_given_target_numeric_overflow_will_preflight_both_sides_before_update() -> None:
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    source = _account(account_id=1, balance=Decimal("100"))
    target = _account(account_id=2, balance=Decimal("999999999999.99"))
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: source, 2: target})
    service = _svc(account_repo)

    with pytest.raises(BusinessError, match="超出可儲存範圍"):
        await service._apply_balance(
            _transfer_tx(from_id=1, to_id=2, amount=Decimal("0.01")),
            multiplier=1,
            locked_accounts={1: source, 2: target},
        )

    account_repo.update_instance.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_validate_create_given_transfer_will_lock_complete_account_graph() -> None:
    """Transaction create在任何write前依共同順序鎖定來源與目標Account。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    source = _account(account_id=20)
    target = _account(account_id=10)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={10: target, 20: source})
    service = _svc(account_repo)
    obj_in = TransactionCreate(
        account_id=20,
        category_id=None,
        transfer_account_id=10,
        transaction_type=FinanceTransactionType.TRANSFER,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    locked = await service._validate_create(user_id=3, obj_in=obj_in)

    assert locked == {10: target, 20: source}
    account_repo.lock_accounts_for_update_ordered.assert_awaited_once_with(3, [20, 10])
    account_repo.get_by_user_and_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_validate_create_given_missing_participant_will_raise_conflict_before_write() -> None:
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    source = _account(account_id=20)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={20: source})
    service = _svc(account_repo)
    obj_in = TransactionCreate(
        account_id=20,
        category_id=None,
        transfer_account_id=10,
        transaction_type=FinanceTransactionType.TRANSFER,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    with pytest.raises(ConflictError, match="不存在或已封存"):
        await service._validate_create(user_id=3, obj_in=obj_in)

    account_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_authorized_tx_for_update_given_active_transaction_will_use_row_lock() -> None:
    """PATCH／DELETE共用owner-scoped active Transaction row lock。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    tx = cast(FinanceTransaction, SimpleNamespace(id=8))
    transaction_repo.get_by_user_and_id_for_update = AsyncMock(return_value=tx)
    service = _svc(account_repo, transaction_repo)

    result = await service._get_authorized_tx_for_update(user_id=4, tx_id=8)

    assert result is tx
    transaction_repo.get_by_user_and_id_for_update.assert_awaited_once_with(user_id=4, tx_id=8)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_transaction_given_active_transaction_will_lock_row_before_mutation() -> None:
    """DELETE必須從row lock取得回沖依據，不能使用一般read。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = _account(user_id=4)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: account})
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    tx = cast(
        FinanceTransaction,
        SimpleNamespace(
            id=8,
            account_id=1,
            transfer_account_id=None,
            transaction_type=FinanceTransactionType.ADJUSTMENT_ADD.value,
            amount=Decimal("10"),
        ),
    )
    transaction_repo.get_by_user_and_id_for_update = AsyncMock(return_value=tx)
    service = _svc(account_repo, transaction_repo)
    service.goal_repo.list_active_or_completed_linked_to_account_for_update = AsyncMock(return_value=[])

    result = await service.delete_transaction(user_id=4, tx_id=8)

    assert result is True
    transaction_repo.get_by_user_and_id_for_update.assert_awaited_once_with(user_id=4, tx_id=8)
    transaction_repo.get_by_user_and_id.assert_not_called()
    account_repo.get_by_user_and_id.assert_not_called()
    transaction_repo.soft_delete.assert_awaited_once_with(8)
    service.goal_repo.list_active_or_completed_linked_to_account_for_update.assert_awaited_once_with(4, 1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_transfer_given_missing_participant_will_reject_before_any_balance_write() -> None:
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    source = _account(account_id=1)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={1: source})
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    tx = _transfer_tx(from_id=1, to_id=2, amount=Decimal("100"))
    tx.id = 8
    transaction_repo.get_by_user_and_id_for_update = AsyncMock(return_value=tx)
    service = _svc(account_repo, transaction_repo)

    with pytest.raises(ConflictError, match="不存在或已封存"):
        await service.delete_transaction(user_id=4, tx_id=8)

    account_repo.update_instance.assert_not_awaited()
    transaction_repo.soft_delete.assert_not_awaited()
    cast(AsyncMock, service.session.commit).assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delta_balance_given_liability_transfer_in_delta_will_reduce_debt() -> None:
    """轉帳至信用卡（繳款）的 raw delta 為正時，欠款應減少。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    cc = _account(nature=FinanceAccountNature.LIABILITY.value, balance=Decimal("3000"))
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=cc)
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    await svc._apply_stored_deltas({cc.id: svc._cashflow_to_stored(cc, Decimal("500"))}, {cc.id: cc})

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
    await svc._apply_stored_deltas({bank.id: svc._cashflow_to_stored(bank, Decimal("-200"))}, {bank.id: bank})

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
        await svc._apply_stored_deltas({cc.id: svc._cashflow_to_stored(cc, Decimal("1500"))}, {cc.id: cc})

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


def _transfer_tx(*, from_id: int, to_id: int, amount: Decimal) -> FinanceTransaction:
    return cast(
        FinanceTransaction,
        SimpleNamespace(
            transaction_type=FinanceTransactionType.TRANSFER.value,
            account_id=from_id,
            transfer_account_id=to_id,
            amount=amount,
        ),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_lock_transaction_accounts_given_transfer_will_use_complete_ordered_graph() -> None:
    """Transaction mutation依account_id升序批次鎖定完整graph。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    bank_from = _account(account_id=20, balance=Decimal("5000"))
    bank_to = _account(account_id=10, balance=Decimal("10000"))
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={10: bank_to, 20: bank_from})
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    tx = _transfer_tx(from_id=20, to_id=10, amount=Decimal("500"))
    locked = await svc._lock_transaction_accounts(1, tx)

    assert locked == {10: bank_to, 20: bank_from}
    account_repo.lock_accounts_for_update_ordered.assert_awaited_once_with(1, [20, 10])
    account_repo.get_by_user_and_id_for_update.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_apply_balance_given_transfer_will_apply_correct_deltas() -> None:
    """M-R3-06：transfer 鎖定後 from 減、to 加（資產帳戶）。"""
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    bank_from = _account(account_id=10, balance=Decimal("5000"))
    bank_to = _account(account_id=20, balance=Decimal("10000"))
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={10: bank_from, 20: bank_to})
    account_repo.update_instance = AsyncMock()

    svc = _svc(account_repo)
    await svc._apply_balance(
        _transfer_tx(from_id=10, to_id=20, amount=Decimal("1000")),
        multiplier=1,
        locked_accounts={10: bank_from, 20: bank_to},
    )

    assert account_repo.update_instance.await_count == 2
    from_update = account_repo.update_instance.await_args_list[0][0][1]["current_balance"]
    to_update = account_repo.update_instance.await_args_list[1][0][1]["current_balance"]
    assert from_update == Decimal("4000")
    assert to_update == Decimal("11000")


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transaction_type", "category_id", "transfer_account_id"),
    [
        (FinanceTransactionType.EXPENSE, 5, None),
        (FinanceTransactionType.TRANSFER, None, 2),
    ],
)
async def test_create_transaction_given_client_uuid_taken_by_other_user_will_raise_conflict(
    transaction_type: FinanceTransactionType,
    category_id: int | None,
    transfer_account_id: int | None,
) -> None:
    """client_uuid 已被其他使用者占用：不論交易類型一律 409，不誤報找不到分類、也不回 500（L-034）。"""
    accounts = {1: _account(account_id=1, balance=Decimal("1000")), 2: _account(account_id=2, balance=Decimal("0"))}
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value=accounts)
    category_repo = AsyncMock(spec=FinanceCategoryRepository)
    category_repo.get_by_user_and_id_for_reference = AsyncMock(
        return_value=SimpleNamespace(id=5, category_type=FinanceCategoryType.EXPENSE.value)
    )
    transaction_repo = AsyncMock(spec=FinanceTransactionRepository)
    transaction_repo.create = AsyncMock(side_effect=_raise_db_client_uuid_violation)
    svc = _svc(account_repo, transaction_repo=transaction_repo, category_repo=category_repo)
    obj_in = TransactionCreate(
        account_id=1,
        category_id=category_id,
        transfer_account_id=transfer_account_id,
        transaction_type=transaction_type,
        amount=Decimal("100"),
        transaction_at=now_utc(),
        merchant=None,
        description=None,
        note=None,
    )

    with pytest.raises(ConflictError, match="用戶端識別碼衝突"):
        await svc._create_transaction_uncommitted(user_id=1, obj_in=obj_in)

    account_repo.update_instance.assert_not_called()
