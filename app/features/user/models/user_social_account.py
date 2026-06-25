from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.user.models import User


class UserSocialAccount(Base, TimestampMixin):
    __tablename__ = "user_social_accounts"
    __table_args__ = (
        UniqueConstraint("provider", "provider_id", name="uq_social_account_provider"),
        {"comment": "使用者第三方登入綁定表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    # 核心欄位：記錄是哪家供應商，以及供應商給的 ID
    provider: Mapped[str] = mapped_column(String(50), nullable=False, comment="如: google")
    provider_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True, comment="第三方唯一識別碼 (sub)")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="第三方回傳的信箱(備查)")

    # 關聯回 User 主表
    user: Mapped[User] = relationship(back_populates="social_accounts", lazy="raise")
