"""workout_session_user_start_index

Revision ID: a7d3e91c5b24
Revises: c174a2a75760
Create Date: 2026-10-13 10:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7d3e91c5b24"
down_revision: str | Sequence[str] | None = "c174a2a75760"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index("ix_workout_session_user_start", "workout_sessions", ["user_id", "start_time"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_workout_session_user_start", table_name="workout_sessions")
