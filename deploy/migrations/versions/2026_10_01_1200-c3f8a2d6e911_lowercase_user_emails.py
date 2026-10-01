"""lowercase_user_emails

Email 入口已一律轉小寫（Nathan review S6）；把既有大小寫混用的 users.email 一併轉成小寫，
讓既有的 users.email UNIQUE 約束對所有資料列都等同「不分大小寫唯一」，不需要另外加 lower(email) index。

若有兩筆以上的 email 在忽略大小寫後重複，轉小寫會違反 UNIQUE 約束，因此先偵測並中止，
列出重複的信箱，由人工合併帳號後再重跑。

Revision ID: c3f8a2d6e911
Revises: b7d2f4a91c05
Create Date: 2026-10-01 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3f8a2d6e911"
down_revision: str | Sequence[str] | None = "b7d2f4a91c05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    duplicates = (
        bind.execute(sa.text("SELECT lower(email) FROM users GROUP BY lower(email) HAVING count(*) > 1 ORDER BY 1"))
        .scalars()
        .all()
    )
    if duplicates:
        raise RuntimeError(
            "users.email 忽略大小寫後有重複，無法轉小寫；請先人工合併這些帳號後再執行 migration："
            + ", ".join(duplicates)
        )
    op.execute(sa.text("UPDATE users SET email = lower(email) WHERE email <> lower(email)"))


def downgrade() -> None:
    """Downgrade schema.

    原本的大小寫無法還原，也不需要還原：全小寫的 email 對舊版程式仍然有效。
    """
