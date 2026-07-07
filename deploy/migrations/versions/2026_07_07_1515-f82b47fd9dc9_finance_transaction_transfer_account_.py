"""finance_transaction_transfer_account_check

Revision ID: f82b47fd9dc9
Revises: 7fcd972027a2
Create Date: 2026-07-07 15:15:55.588904

H-07：transfer 類型必須有 transfer_account_id；其餘類型必須為 NULL。
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f82b47fd9dc9"
down_revision: str | Sequence[str] | None = "7fcd972027a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """升級：清理無效資料後加上 CHECK 約束。"""
    op.execute(
        """
        UPDATE finance_transactions
        SET transfer_account_id = NULL
        WHERE transaction_type != 'transfer'
          AND transfer_account_id IS NOT NULL
        """
    )
    op.create_check_constraint(
        "ck_finance_transaction_transfer_account_id",
        "finance_transactions",
        "(transaction_type = 'transfer') = (transfer_account_id IS NOT NULL)",
    )


def downgrade() -> None:
    """降級：移除 CHECK 約束。"""
    op.drop_constraint(
        "ck_finance_transaction_transfer_account_id",
        "finance_transactions",
        type_="check",
    )
