from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from .user import User


class EmailVerificationToken(Base, TimestampMixin):
    __tablename__ = "email_verification_tokens"
    __table_args__ = ({"comment": "Email 驗證 token（用於兩階段註冊啟用帳號）"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="關聯使用者ID",
    )
    token_hash: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
        comment="驗證 token 雜湊（避免明文 token 洩漏）",
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        comment="token 失效時間",
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="token 已使用時間（成功驗證後寫入）",
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="token 被撤銷時間（例如 resend 時撤銷舊 token）",
    )

    user: Mapped[User] = relationship("User", back_populates="email_verification_tokens")

    @property
    def is_valid(self) -> bool:
        """Token 是否仍可使用（未過期、未使用、未撤銷）"""
        return self.used_at is None and self.revoked_at is None and self.expires_at > datetime.now(UTC)
