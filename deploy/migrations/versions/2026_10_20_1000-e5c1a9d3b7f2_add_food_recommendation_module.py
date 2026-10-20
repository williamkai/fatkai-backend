"""add_food_recommendation_module

新增 FOOD_RECOMMENDATION 模組代碼：system_modules 資料列由 bootstrap 寫入，
這裡只同步 system_modules.code 的欄位註解。

Revision ID: e5c1a9d3b7f2
Revises: d4b8e2f7a915
Create Date: 2026-10-20 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5c1a9d3b7f2"
down_revision: str | Sequence[str] | None = "d4b8e2f7a915"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_COMMENT = "模組代碼 (EXERCISE_LIB, FOOD_LIB, BODY_METRIC, DIET_LOG, WORKOUT_LOG, FILES, NOTE, FINANCE, CHAT, DATE_INVITE, IMAGE_TOON, FITNESS_COACHING)"
_NEW_COMMENT = "模組代碼 (EXERCISE_LIB, FOOD_LIB, BODY_METRIC, DIET_LOG, WORKOUT_LOG, FILES, NOTE, FINANCE, CHAT, DATE_INVITE, IMAGE_TOON, FITNESS_COACHING, FOOD_RECOMMENDATION)"


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "system_modules",
        "code",
        existing_type=sa.VARCHAR(length=50),
        comment=_NEW_COMMENT,
        existing_comment=_OLD_COMMENT,
        existing_nullable=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "system_modules",
        "code",
        existing_type=sa.VARCHAR(length=50),
        comment=_OLD_COMMENT,
        existing_comment=_NEW_COMMENT,
        existing_nullable=False,
    )
