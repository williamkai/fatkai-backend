from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin
from app.features.notification.constants import (
    PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH,
    PUSH_SUBSCRIPTION_KEY_MAX_LENGTH,
    PUSH_SUBSCRIPTION_USER_AGENT_MAX_LENGTH,
)

if TYPE_CHECKING:
    from app.features.user.models import User


class PushSubscription(Base, TimestampMixin):
    """使用者瀏覽器／PWA 的 Web Push 訂閱端點；同一 endpoint 全站唯一，換裝置或換帳號登入
    時直接覆寫既有 row 的歸屬（見 NotificationService.subscribe），不額外保留歷史紀錄。"""

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        UniqueConstraint("endpoint", name="uq_push_subscriptions_endpoint"),
        {"comment": "Web Push 訂閱表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    endpoint: Mapped[str] = mapped_column(
        String(PUSH_SUBSCRIPTION_ENDPOINT_MAX_LENGTH), nullable=False, comment="推播服務端點網址"
    )
    p256dh: Mapped[str] = mapped_column(
        String(PUSH_SUBSCRIPTION_KEY_MAX_LENGTH), nullable=False, comment="訂閱公鑰 (P-256 ECDH)"
    )
    auth: Mapped[str] = mapped_column(String(PUSH_SUBSCRIPTION_KEY_MAX_LENGTH), nullable=False, comment="訂閱驗證密鑰")
    user_agent: Mapped[str | None] = mapped_column(
        String(PUSH_SUBSCRIPTION_USER_AGENT_MAX_LENGTH), nullable=True, comment="訂閱來源瀏覽器 User-Agent"
    )

    user: Mapped[User] = relationship(lazy="raise")
