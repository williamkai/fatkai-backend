"""add_missing_fk_indexes_drop_redundant

補齊缺漏的 FK 索引（coaching_relationships.ended_by_user_id、
date_invite_responses.selected_location_id、date_locations.image_file_id），
新增交易表 PWA /sync 用的 (user_id, updated_at, id) 複合索引，
並移除被 ix_notes_visibility_updated 最左前綴覆蓋的冗餘 ix_notes_visibility。

Revision ID: a7e3c9b5d1f4
Revises: f6d2b8e4c1a3
Create Date: 2026-10-30 10:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7e3c9b5d1f4"
down_revision: str | Sequence[str] | None = "f6d2b8e4c1a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        op.f("ix_coaching_relationships_ended_by_user_id"),
        "coaching_relationships",
        ["ended_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_date_invite_responses_selected_location_id"),
        "date_invite_responses",
        ["selected_location_id"],
        unique=False,
    )
    op.create_index(op.f("ix_date_locations_image_file_id"), "date_locations", ["image_file_id"], unique=False)
    op.create_index(
        "ix_finance_transaction_user_updated",
        "finance_transactions",
        ["user_id", "updated_at", "id"],
        unique=False,
    )
    op.drop_index(op.f("ix_notes_visibility"), table_name="notes")


def downgrade() -> None:
    """Downgrade schema."""
    op.create_index(op.f("ix_notes_visibility"), "notes", ["visibility"], unique=False)
    op.drop_index("ix_finance_transaction_user_updated", table_name="finance_transactions")
    op.drop_index(op.f("ix_date_locations_image_file_id"), table_name="date_locations")
    op.drop_index(op.f("ix_date_invite_responses_selected_location_id"), table_name="date_invite_responses")
    op.drop_index(op.f("ix_coaching_relationships_ended_by_user_id"), table_name="coaching_relationships")
