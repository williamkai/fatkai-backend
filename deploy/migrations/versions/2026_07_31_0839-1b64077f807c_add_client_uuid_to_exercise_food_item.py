"""add_client_uuid_to_exercise_food_item

Revision ID: 1b64077f807c
Revises: c9ddc83094d4
Create Date: 2026-07-31 08:39:20.926819

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "1b64077f807c"
down_revision: str | Sequence[str] | None = "c9ddc83094d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CLIENT_UUID_COMMENT = "客戶端UUID (App離線生成，同步冪等鍵)"
_TABLES: tuple[str, ...] = ("exercises", "food_items")


def upgrade() -> None:
    """Upgrade schema."""
    # Step 1：加欄位（nullable=True，先讓舊資料可以存在）
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("client_uuid", postgresql.UUID(as_uuid=True), nullable=True, comment=_CLIENT_UUID_COMMENT),
        )

    # Step 2：Backfill 舊有資料（PostgreSQL 13+ 內建 gen_random_uuid()，不需額外擴充套件）
    for table in _TABLES:
        op.execute(f"UPDATE {table} SET client_uuid = gen_random_uuid() WHERE client_uuid IS NULL")  # noqa: S608

    # Step 3：改成 NOT NULL + 建立唯一索引
    for table in _TABLES:
        op.alter_column(table, "client_uuid", nullable=False)
        op.create_index(op.f(f"ix_{table}_client_uuid"), table, ["client_uuid"], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    for table in reversed(_TABLES):
        op.drop_index(op.f(f"ix_{table}_client_uuid"), table_name=table)
        op.drop_column(table, "client_uuid")
