"""add_date_invite_location_snapshot

Revision ID: e4a7c1d93b62
Revises: 85544f9f2971
Create Date: 2026-09-29 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e4a7c1d93b62"
down_revision: str | Sequence[str] | None = "85544f9f2971"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "date_invite_locations",
        sa.Column(
            "location_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment="定案當下的地點資料快照（僅定案那筆有值）；NULL 時退回即時地點",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("date_invite_locations", "location_snapshot")
