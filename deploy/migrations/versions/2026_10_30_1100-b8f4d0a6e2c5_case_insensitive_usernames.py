"""username 保留大小寫並以 lower(username) 保證唯一。

既有大小寫碰撞須先由人工處理；migration 不會改名或合併 User。
索引變更使用交易式 DDL，失敗時整個 revision 回滾，可修正資料後重跑。

Revision ID: b8f4d0a6e2c5
Revises: a7e3c9b5d1f4
Create Date: 2026-10-30 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8f4d0a6e2c5"
down_revision: str | Sequence[str] | None = "a7e3c9b5d1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """先檢查歷史資料，再取代原本區分大小寫的 unique index。"""
    users = sa.table("users", sa.column("username", sa.String(50)))
    normalized_username = sa.func.lower(users.c.username)
    duplicates = (
        op.get_bind()
        .execute(
            sa.select(normalized_username)
            .where(users.c.username.is_not(None))
            .group_by(normalized_username)
            .having(sa.func.count() > 1)
            .order_by(normalized_username)
        )
        .scalars()
        .all()
    )
    if duplicates:
        raise RuntimeError(
            "users.username 忽略大小寫後有重複，無法建立唯一索引；"
            "請先人工處理這些帳號後再執行 migration；"
            "復原方式見 docs/operations/migration-failure-recovery.md：" + ", ".join(duplicates)
        )
    op.create_index("uq_users_username_lower", "users", [sa.func.lower(sa.column("username"))], unique=True)
    op.drop_index(op.f("ix_users_username"), table_name="users")


def downgrade() -> None:
    """還原原索引；username 原始大小寫始終未變更。"""
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=True)
    op.drop_index("uq_users_username_lower", table_name="users")
