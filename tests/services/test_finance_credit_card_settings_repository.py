from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import ScalarResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.repositories import FinanceCreditCardSettingsRepository


@pytest.mark.unit
@pytest.mark.asyncio
async def test_upsert_by_account_id_given_settings_will_use_single_on_conflict_statement() -> None:
    session = AsyncMock(spec=AsyncSession)
    scalar_result = MagicMock(spec=ScalarResult)
    expected = object()
    scalar_result.one.return_value = expected
    session.scalars = AsyncMock(return_value=scalar_result)
    repository = FinanceCreditCardSettingsRepository(session)

    result = await repository.upsert_by_account_id(
        7,
        {"credit_limit": Decimal("50000"), "billing_day": 8, "payment_due_day": 25},
    )

    statement = session.scalars.await_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "INSERT INTO finance_credit_card_settings" in sql
    assert "ON CONFLICT (account_id) DO UPDATE" in sql
    assert "updated_at = now()" in sql
    assert "RETURNING finance_credit_card_settings" in sql
    assert session.scalars.await_args.kwargs["execution_options"] == {"populate_existing": True}
    session.flush.assert_awaited_once()
    assert result is expected
