from decimal import Decimal
from uuid import uuid4

from app.features.finance.models import FinanceAccount, FinanceGoal
from app.shared.constants import FinanceAccountNature, FinanceAccountType, FinanceGoalStatus
from tests.support.integration_database import AsyncSessionFactory


class LegacyFinanceScenarioFactory:
    """只建立無法由現行 API 產生的 Finance legacy 狀態。"""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def create_dual_goals(self, *, user_id: int) -> int:
        async with self._session_factory() as session:
            account = FinanceAccount(
                user_id=user_id,
                name="活儲",
                account_type=FinanceAccountType.BANK.value,
                account_nature=FinanceAccountNature.ASSET.value,
                currency="TWD",
                initial_balance=Decimal("10000.00"),
                current_balance=Decimal("10000.00"),
                client_uuid=uuid4(),
            )
            session.add(account)
            await session.flush()
            session.add_all(self._build_goals(user_id=user_id, account_id=account.id))
            await session.commit()
            return account.id

    @staticmethod
    def _build_goals(*, user_id: int, account_id: int) -> list[FinanceGoal]:
        return [
            FinanceGoal(
                user_id=user_id,
                name="旅遊基金",
                target_amount=Decimal("10000.00"),
                current_amount=Decimal("10000.00"),
                linked_account_id=account_id,
                status=FinanceGoalStatus.COMPLETED.value,
                client_uuid=uuid4(),
            ),
            FinanceGoal(
                user_id=user_id,
                name="買車基金",
                target_amount=Decimal("50000.00"),
                current_amount=Decimal("10000.00"),
                linked_account_id=account_id,
                status=FinanceGoalStatus.ACTIVE.value,
                client_uuid=uuid4(),
            ),
        ]
