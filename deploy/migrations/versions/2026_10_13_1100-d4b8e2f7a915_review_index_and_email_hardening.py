"""review_index_and_email_hardening

Nathan 審查 S22／S23／S26：
- file_resources.url 加唯一索引（一檔一列，並讓殘檔掃描走索引）
- 移除 6 個欄位被另一個索引最左前綴完整覆蓋的重複索引
- users.email 加 CHECK (email = lower(email))，資料庫層保證小寫

Revision ID: d4b8e2f7a915
Revises: a7d3e91c5b24
Create Date: 2026-10-13 11:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4b8e2f7a915"
down_revision: str | Sequence[str] | None = "a7d3e91c5b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (索引名稱, 資料表, 欄位)：由另一個以這些欄位開頭的索引覆蓋，移除後查詢與外鍵動作不受影響
_REDUNDANT_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_note_file_attachments_file_resource_id", "note_file_attachments", "file_resource_id"),
    ("ix_note_file_attachments_note_id", "note_file_attachments", "note_id"),
    ("ix_date_invites_host_user_id", "date_invites", "host_user_id"),
    ("ix_date_locations_host_user_id", "date_locations", "host_user_id"),
    ("ix_date_invite_guests_invite_id", "date_invite_guests", "invite_id"),
    ("ix_date_invite_locations_invite_id", "date_invite_locations", "invite_id"),
)


def upgrade() -> None:
    """Upgrade schema."""
    # 前置條件（見 docs/operations/review-fix-prerelease-checks.md）：file_resources.url 無重複。
    # 有重複時這裡會以 unique violation 失敗並整支回滾，須先人工清理。
    op.create_index("uq_file_resources_url", "file_resources", ["url"], unique=True)

    for name, table, _column in _REDUNDANT_INDEXES:
        op.drop_index(name, table_name=table, if_exists=True)

    # 既有資料先轉小寫；轉小寫後若造成兩個帳號同信箱，這個 UPDATE 會因 ix_users_email 唯一索引而失敗（須人工合併）
    op.execute("UPDATE users SET email = lower(email) WHERE email <> lower(email)")
    op.create_check_constraint("ck_users_email_lowercase", "users", "email = lower(email)")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_users_email_lowercase", "users", type_="check")

    for name, table, column in _REDUNDANT_INDEXES:
        op.create_index(name, table, [column], unique=False)

    op.drop_index("uq_file_resources_url", table_name="file_resources")
