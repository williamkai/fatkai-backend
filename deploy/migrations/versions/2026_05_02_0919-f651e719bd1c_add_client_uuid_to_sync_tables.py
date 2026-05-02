"""add_client_uuid_to_sync_tables

Revision ID: f651e719bd1c
Revises: f72ec69d6c48
Create Date: 2026-05-02 09:19:06.766003

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f651e719bd1c"
down_revision: str | Sequence[str] | None = "f72ec69d6c48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_SYNC_TABLES = [
    "body_metric_logs",
    "diet_logs",
    "notes",
    "workout_sessions",
    "workout_sets",
]


def upgrade() -> None:
    """Upgrade schema."""
    # Step 1：加欄位（nullable=True，先讓舊資料可以存在）
    for table in _SYNC_TABLES:
        op.add_column(
            table,
            sa.Column(
                "client_uuid", sa.String(length=36), nullable=True, comment="客戶端UUID (App離線生成，同步冪等鍵)"
            ),
        )

    # Step 2：Backfill 舊有資料（用 PostgreSQL 內建的 gen_random_uuid()）
    # 注意：gen_random_uuid() 在 PostgreSQL 13+ 內建，不需要擴充套件
    for table in _SYNC_TABLES:
        op.execute(f"UPDATE {table} SET client_uuid = gen_random_uuid()::text WHERE client_uuid IS NULL")  # noqa: S608

    # Step 3：改成 NOT NULL + 建立唯一索引
    for table in _SYNC_TABLES:
        op.alter_column(table, "client_uuid", nullable=False)
        op.create_index(op.f(f"ix_{table}_client_uuid"), table, ["client_uuid"], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    for table in reversed(_SYNC_TABLES):
        op.drop_index(op.f(f"ix_{table}_client_uuid"), table_name=table)
        op.drop_column(table, "client_uuid")
