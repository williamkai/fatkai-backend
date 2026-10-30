"""FinanceGoalService 單元測試。"""

from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction

from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.features.finance.models import FinanceAccount, FinanceGoal
from app.features.finance.repositories import FinanceAccountRepository, FinanceGoalRepository
from app.features.finance.schemas.goal_schema import GoalCreate, GoalRead, GoalUpdate
from app.features.finance.services.finance_goal_service import FinanceGoalService
from app.shared.constants import FinanceAccountNature, FinanceGoalStatus


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_account_bindable_given_leaf_account_will_lock_account_row() -> None:
    """Goal 綁定與child create共用Account row lock，避免Leaf競態。"""
    session = AsyncMock(spec=AsyncSession)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = SimpleNamespace(id=7, deleted_at=None, account_nature=FinanceAccountNature.ASSET.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=account)
    account_repo.parent_ids_with_children = AsyncMock(return_value=frozenset())
    service = FinanceGoalService(session, goal_repo, account_repo)

    result = await service._assert_account_bindable_for_goal(user_id=3, account_id=7)

    assert result is account
    account_repo.get_by_user_and_id_for_update.assert_awaited_once_with(3, 7)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_assert_account_bindable_given_liability_account_will_reject() -> None:
    """Liability帳戶（信用卡／貸款）餘額代表負債，不可綁定財務目標。"""
    session = AsyncMock(spec=AsyncSession)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = SimpleNamespace(id=7, deleted_at=None, account_nature=FinanceAccountNature.LIABILITY.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=account)
    service = FinanceGoalService(session, goal_repo, account_repo)

    with pytest.raises(BusinessError, match="負債帳戶不可綁定財務目標"):
        await service._assert_account_bindable_for_goal(user_id=3, account_id=7)

    account_repo.parent_ids_with_children.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_lock_goal_update_context_given_linked_account_will_lock_account_before_fresh_goal() -> None:
    """Goal update與Transaction sync共用Account→Goal鎖序。"""
    events: list[str] = []
    account = cast(FinanceAccount, SimpleNamespace(id=7, deleted_at=None, current_balance=Decimal("50")))
    goal = cast(
        FinanceGoal,
        SimpleNamespace(id=8, linked_account_id=7, status=FinanceGoalStatus.ACTIVE.value),
    )
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    goal_repo.get_by_user_and_id = AsyncMock(return_value=goal)

    async def lock_accounts(user_id: int, account_ids: list[int]) -> dict[int, FinanceAccount]:
        assert (user_id, account_ids) == (3, [7])
        events.append("account")
        return {7: account}

    async def lock_goal(user_id: int, goal_id: int) -> FinanceGoal:
        assert (user_id, goal_id) == (3, 8)
        events.append("goal")
        return goal

    account_repo.lock_accounts_for_update_ordered = AsyncMock(side_effect=lock_accounts)
    goal_repo.get_by_user_and_id_for_update = AsyncMock(side_effect=lock_goal)
    service = FinanceGoalService(AsyncMock(spec=AsyncSession), goal_repo, account_repo)

    locked_goal, target_account = await service._lock_goal_update_context(
        3,
        8,
        GoalUpdate.model_validate({"target_amount": "40"}),
    )

    assert events == ["account", "goal"]
    assert (locked_goal, target_account) == (goal, account)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_lock_goal_update_context_given_concurrent_move_will_conflict() -> None:
    """等待後Goal已移至未鎖Account時拒絕重試，避免反向補鎖。"""
    candidate = cast(FinanceGoal, SimpleNamespace(id=8, linked_account_id=7))
    moved = cast(FinanceGoal, SimpleNamespace(id=8, linked_account_id=9))
    account = cast(FinanceAccount, SimpleNamespace(id=7, deleted_at=None))
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={7: account})
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    goal_repo.get_by_user_and_id = AsyncMock(return_value=candidate)
    goal_repo.get_by_user_and_id_for_update = AsyncMock(return_value=moved)
    service = FinanceGoalService(AsyncMock(spec=AsyncSession), goal_repo, account_repo)

    with pytest.raises(ConflictError, match="已被其他請求修改"):
        await service._lock_goal_update_context(3, 8, GoalUpdate.model_validate({"target_amount": "40"}))


def _archived_goal_on_closed_account() -> tuple[FinanceGoalService, AsyncMock, AsyncMock, FinanceGoal]:
    """封存目標綁定的帳戶已關閉（鎖不到）。"""
    goal = cast(
        FinanceGoal,
        SimpleNamespace(id=8, user_id=3, linked_account_id=7, status=FinanceGoalStatus.ARCHIVED.value),
    )
    session = AsyncMock(spec=AsyncSession)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account_repo.lock_accounts_for_update_ordered = AsyncMock(return_value={})
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    goal_repo.get_by_user_and_id = AsyncMock(return_value=goal)
    goal_repo.get_by_user_and_id_for_update = AsyncMock(return_value=goal)
    goal_repo.update_instance = AsyncMock(return_value=goal)
    service = FinanceGoalService(session, goal_repo, account_repo)
    return service, session, goal_repo, goal


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_archived_goal_on_closed_account_will_allow_non_account_fields() -> None:
    """封存目標的帳戶已關閉時，改名／備註不再被「請重試」永遠擋住。"""
    service, session, goal_repo, goal = _archived_goal_on_closed_account()
    read = cast(GoalRead, SimpleNamespace(id=8))
    service._to_read = AsyncMock(return_value=read)  # type: ignore[method-assign]

    result = await service.update_goal(3, 8, GoalUpdate.model_validate({"name": "新名稱"}))

    assert result is read
    goal_repo.update_instance.assert_awaited_once_with(goal, {"name": "新名稱"})
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_goal_given_closed_account_and_reactivate_will_raise_clear_conflict() -> None:
    """要恢復為進行中須先改綁，回明確訊息而不是誤導的「請重試」。"""
    service, session, goal_repo, _ = _archived_goal_on_closed_account()

    with pytest.raises(ConflictError, match="綁定帳戶已關閉"):
        await service.update_goal(3, 8, GoalUpdate.model_validate({"status": "active"}))

    goal_repo.update_instance.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_lock_goal_update_context_given_non_archived_goal_missing_account_will_conflict() -> None:
    """非封存目標鎖不到原帳戶屬真正的併發異動，維持請重試。"""
    service, _, _, goal = _archived_goal_on_closed_account()
    goal.status = FinanceGoalStatus.ACTIVE.value

    with pytest.raises(ConflictError, match="已被其他請求修改"):
        await service._lock_goal_update_context(3, 8, GoalUpdate.model_validate({"name": "x"}))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_goal_given_refetch_returns_none_will_not_commit() -> None:
    """write成功後detail refetch若查無資料，必須在commit前失敗，避免durable寫入卻回錯誤。"""
    session = AsyncMock(spec=AsyncSession)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = cast(
        FinanceAccount,
        SimpleNamespace(
            id=7,
            deleted_at=None,
            current_balance=Decimal("0"),
            account_nature=FinanceAccountNature.ASSET.value,
        ),
    )
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=account)
    account_repo.parent_ids_with_children = AsyncMock(return_value=frozenset())
    goal_repo.exists_non_archived_for_linked_account = AsyncMock(return_value=False)
    goal_repo.get_by_user_and_client_uuid = AsyncMock(return_value=None)
    goal_repo.create = AsyncMock(return_value=SimpleNamespace(id=8))
    goal_repo.get_by_user_and_id = AsyncMock(return_value=None)
    nested = AsyncMock(spec=AsyncSessionTransaction)
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    session.begin_nested = MagicMock(return_value=nested)
    service = FinanceGoalService(session, goal_repo, account_repo)

    obj_in = GoalCreate.model_validate({"name": "旅遊基金", "target_amount": "10000", "linked_account_id": 7})

    with pytest.raises(NotFoundError, match="找不到該財務目標"):
        await service.create_goal(user_id=3, obj_in=obj_in)

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_goal_given_same_uuid_committed_while_waiting_lock_will_return_existing() -> None:
    """同 key 並行重送在等 Account 鎖時由另一請求建立，取得鎖後應回傳既有 Goal 而非 409。"""
    session = AsyncMock(spec=AsyncSession)
    goal_repo = AsyncMock(spec=FinanceGoalRepository)
    account_repo = AsyncMock(spec=FinanceAccountRepository)
    account = SimpleNamespace(id=7, deleted_at=None, account_nature=FinanceAccountNature.ASSET.value)
    account_repo.get_by_user_and_id_for_update = AsyncMock(return_value=account)
    account_repo.parent_ids_with_children = AsyncMock(return_value=frozenset())
    winner = SimpleNamespace(id=8)
    goal_repo.get_by_user_and_client_uuid = AsyncMock(side_effect=[None, winner])
    service = FinanceGoalService(session, goal_repo, account_repo)
    expected = MagicMock(spec=GoalRead)
    service._to_read = AsyncMock(return_value=expected)  # type: ignore[method-assign]
    obj_in = GoalCreate.model_validate({"name": "旅遊基金", "target_amount": "10000", "linked_account_id": 7})

    result = await service.create_goal(user_id=3, obj_in=obj_in)

    assert result is expected
    service._to_read.assert_awaited_once_with(winner)
    goal_repo.exists_non_archived_for_linked_account.assert_not_awaited()
    goal_repo.create.assert_not_awaited()
    session.commit.assert_not_awaited()
