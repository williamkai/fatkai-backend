"""align_goal_budget_and_profile_constraints

Revision ID: 43fa548c42fe
Revises: 1b77bd1447b6
Create Date: 2026-07-19 08:22:27.159588

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "43fa548c42fe"
down_revision: str | Sequence[str] | None = "1b77bd1447b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """對齊Goal唯一性、Budget週期約束與Profile目標體重精度。"""
    op.drop_constraint("ck_finance_budget_billing_start_day", "finance_budgets", type_="check")
    op.create_check_constraint(
        "ck_finance_budget_period_start",
        "finance_budgets",
        "(period_type = 'monthly' AND billing_start_day BETWEEN 1 AND 31) OR "
        "(period_type = 'yearly' AND billing_start_day BETWEEN 1 AND 12)",
    )
    op.alter_column(
        "finance_budgets",
        "billing_start_day",
        existing_type=sa.INTEGER(),
        comment="每期起算值（monthly為日期1~31；yearly為月份1~12）",
        existing_comment="每期起算日（1~31，例如 2 代表每月 2 號起算）",
        existing_nullable=False,
        existing_server_default=sa.text("1"),
    )
    op.drop_index(
        op.f("uq_finance_goal_active_linked_account"),
        table_name="finance_goals",
        postgresql_where="(((status)::text = 'active'::text) AND (deleted_at IS NULL) AND (linked_account_id IS NOT NULL))",
    )
    op.create_index(
        "uq_finance_goal_non_archived_linked_account",
        "finance_goals",
        ["linked_account_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('active', 'completed') AND deleted_at IS NULL AND linked_account_id IS NOT NULL"
        ),
    )
    op.alter_column(
        "user_profiles",
        "target_weight_kg",
        existing_type=sa.DOUBLE_PRECISION(precision=53),
        type_=sa.Numeric(precision=6, scale=2),
        existing_comment="目標體重 (kg)",
        existing_nullable=True,
        postgresql_using="round(target_weight_kg::numeric, 2)",
    )


def downgrade() -> None:
    """還原Goal active唯一性、Budget舊約束與Profile浮點欄位。"""
    op.alter_column(
        "user_profiles",
        "target_weight_kg",
        existing_type=sa.Numeric(precision=6, scale=2),
        type_=sa.DOUBLE_PRECISION(precision=53),
        existing_comment="目標體重 (kg)",
        existing_nullable=True,
        postgresql_using="target_weight_kg::double precision",
    )
    op.drop_index(
        "uq_finance_goal_non_archived_linked_account",
        table_name="finance_goals",
        postgresql_where=sa.text(
            "status IN ('active', 'completed') AND deleted_at IS NULL AND linked_account_id IS NOT NULL"
        ),
    )
    op.create_index(
        op.f("uq_finance_goal_active_linked_account"),
        "finance_goals",
        ["linked_account_id"],
        unique=True,
        postgresql_where="(((status)::text = 'active'::text) AND (deleted_at IS NULL) AND (linked_account_id IS NOT NULL))",
    )
    op.alter_column(
        "finance_budgets",
        "billing_start_day",
        existing_type=sa.INTEGER(),
        comment="每期起算日（1~31，例如 2 代表每月 2 號起算）",
        existing_comment="每期起算值（monthly為日期1~31；yearly為月份1~12）",
        existing_nullable=False,
        existing_server_default=sa.text("1"),
    )
    op.drop_constraint("ck_finance_budget_period_start", "finance_budgets", type_="check")
    op.create_check_constraint(
        "ck_finance_budget_billing_start_day",
        "finance_budgets",
        "billing_start_day BETWEEN 1 AND 31",
    )
