from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin
from app.features.coaching.constants import TOKEN_HASH_LENGTH


class CoachingInvitation(Base, TimestampMixin):
    """教練發出的私人邀請：單次使用、不指定收件人，只存 token 雜湊。

    狀態不落欄位，由欄位推導（先判已接受，再判撤銷，再判到期，其餘為待接受），
    避免到期時間影響已成立的關係。
    """

    __tablename__ = "coaching_invitations"
    __table_args__ = (
        CheckConstraint(
            "(accepted_by_user_id IS NULL) = (accepted_at IS NULL) "
            "AND (accepted_at IS NULL) = (relationship_id IS NULL)",
            name="ck_coaching_invitations_accepted_triple",
        ),
        CheckConstraint(
            "revoked_at IS NULL OR accepted_at IS NULL",
            name="ck_coaching_invitations_revoked_xor_accepted",
        ),
        CheckConstraint("expires_at > created_at", name="ck_coaching_invitations_expires_after_created"),
        CheckConstraint(
            "accepted_by_user_id IS NULL OR accepted_by_user_id <> coach_user_id",
            name="ck_coaching_invitations_not_self_accept",
        ),
        {"comment": "教練私人邀請（單次使用，只存 token 雜湊）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    coach_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="發出邀請的教練 User ID",
    )
    token_hash: Mapped[str] = mapped_column(
        String(TOKEN_HASH_LENGTH),
        unique=True,
        nullable=False,
        comment="邀請 token 的 SHA-256 hex（原 token 只在建立時顯示一次）",
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="邀請到期時間")
    consent_version: Mapped[int] = mapped_column(Integer, nullable=False, comment="發出當下的同意文案版本")
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="撤銷時間 (NULL 代表未撤銷)",
    )
    accepted_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
        comment="接受邀請的學員 User ID",
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="接受時間 (NULL 代表尚未接受)",
    )
    relationship_id: Mapped[int | None] = mapped_column(
        ForeignKey("coaching_relationships.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
        comment="接受後成立的指導關係ID",
    )
