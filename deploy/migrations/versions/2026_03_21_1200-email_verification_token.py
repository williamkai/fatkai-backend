"""add_email_verification_token

Revision ID: 7a0e5c9f2d1b
Revises: 56241a8f00f7
Create Date: 2026-03-21 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a0e5c9f2d1b"
down_revision: str | Sequence[str] | None = "56241a8f00f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False, comment="主鍵ID"),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="關聯使用者ID"),
        sa.Column("token_hash", sa.String(length=255), nullable=False, comment="驗證 token 雜湊"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False, comment="token 失效時間"),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True, comment="token 已使用時間"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True, comment="token 被撤銷時間"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="建立時間 (UTC)",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="最後更新時間 (UTC)",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_email_verification_tokens_token_hash"),
        comment="Email 驗證 token（用於兩階段註冊啟用帳號）",
    )

    op.create_index("ix_email_verification_tokens_user_id", "email_verification_tokens", ["user_id"], unique=False)
    op.create_index(
        "ix_email_verification_tokens_expires_at",
        "email_verification_tokens",
        ["expires_at"],
        unique=False,
    )
    # 這裡是安全索引：used_at/revoked_at 常用在驗證過濾條件
    op.create_index("ix_email_verification_tokens_used_at", "email_verification_tokens", ["used_at"], unique=False)
    op.create_index(
        "ix_email_verification_tokens_revoked_at",
        "email_verification_tokens",
        ["revoked_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_email_verification_tokens_revoked_at", table_name="email_verification_tokens")
    op.drop_index("ix_email_verification_tokens_used_at", table_name="email_verification_tokens")
    op.drop_index("ix_email_verification_tokens_expires_at", table_name="email_verification_tokens")
    op.drop_index("ix_email_verification_tokens_user_id", table_name="email_verification_tokens")
    op.drop_table("email_verification_tokens")
