"""convert_uuid_columns_to_native_pg_uuid

Revision ID: 9f077525b584
Revises: 661b729a8f20
Create Date: 2026-07-02 11:02:18.651530

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "9f077525b584"
down_revision: str | Sequence[str] | None = "661b729a8f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CLIENT_UUID_COMMENT = "客戶端UUID (App離線生成，同步冪等鍵)"
_CLIENT_UUID_TABLES: tuple[str, ...] = (
    "body_metric_logs",
    "diet_logs",
    "finance_accounts",
    "finance_budgets",
    "finance_categories",
    "finance_goals",
    "finance_transactions",
    "notes",
    "workout_sessions",
    "workout_sets",
)


def _alter_varchar36_to_uuid(table_name: str, column_name: str, *, comment: str) -> None:
    op.alter_column(
        table_name,
        column_name,
        existing_type=sa.VARCHAR(length=36),
        type_=postgresql.UUID(as_uuid=True),
        postgresql_using=f"{column_name}::uuid",
        existing_comment=comment,
        existing_nullable=False,
    )


def _alter_uuid_to_varchar36(table_name: str, column_name: str, *, comment: str) -> None:
    op.alter_column(
        table_name,
        column_name,
        existing_type=postgresql.UUID(as_uuid=True),
        type_=sa.VARCHAR(length=36),
        postgresql_using=f"{column_name}::text",
        existing_comment=comment,
        existing_nullable=False,
    )


def upgrade() -> None:
    """Upgrade schema."""
    for table_name in _CLIENT_UUID_TABLES:
        _alter_varchar36_to_uuid(table_name, "client_uuid", comment=_CLIENT_UUID_COMMENT)

    _alter_varchar36_to_uuid(
        "users",
        "user_uuid",
        comment="公開唯一識別碼 (UUID)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    _alter_uuid_to_varchar36(
        "users",
        "user_uuid",
        comment="公開唯一識別碼 (UUID)",
    )

    for table_name in reversed(_CLIENT_UUID_TABLES):
        _alter_uuid_to_varchar36(table_name, "client_uuid", comment=_CLIENT_UUID_COMMENT)
