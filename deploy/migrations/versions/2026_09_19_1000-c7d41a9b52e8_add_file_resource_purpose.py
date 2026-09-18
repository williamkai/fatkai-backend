"""add_file_resource_purpose

Revision ID: c7d41a9b52e8
Revises: fbce60e2022f
Create Date: 2026-09-19 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7d41a9b52e8"
down_revision: str | Sequence[str] | None = "fbce60e2022f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "file_resources",
        sa.Column(
            "purpose",
            sa.String(length=20),
            server_default="attachment",
            nullable=False,
            comment="用途：attachment=各功能附件（未被引用即為孤兒）/ library=素材庫永久資產（不納入孤兒清除）",
        ),
    )
    op.create_index(op.f("ix_file_resources_purpose"), "file_resources", ["purpose"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_file_resources_purpose"), table_name="file_resources")
    op.drop_column("file_resources", "purpose")
