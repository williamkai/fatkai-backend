"""user_roles_one_default

Revision ID: c4e8a91b2f10
Revises: 58140779f1d0
Create Date: 2026-07-10 10:06:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e8a91b2f10"
down_revision: str | Sequence[str] | None = "58140779f1d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """M-R3-10：確保僅 user 為註冊預設，並以 partial unique index 保證最多一筆 default。"""
    op.execute(sa.text("UPDATE user_roles SET is_default = false WHERE name = 'admin'"))
    op.execute(sa.text("UPDATE user_roles SET is_default = false WHERE name <> 'user'"))
    op.execute(sa.text("UPDATE user_roles SET is_default = true WHERE name = 'user'"))

    op.create_index(
        "uq_user_roles_one_default",
        "user_roles",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("uq_user_roles_one_default", table_name="user_roles")
