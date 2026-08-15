from sqlalchemy import Boolean, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin


class Comment(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "comments"
    __table_args__ = (
        Index("ix_comments_note_created", "note_id", "created_at"),
        Index("ix_comments_parent_created", "parent_comment_id", "created_at"),
        {"comment": "留言表（掛載於 Note 之下，含許願牆留言）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    note_id: Mapped[int] = mapped_column(
        ForeignKey("notes.id", ondelete="CASCADE"),
        nullable=False,
        comment="所屬筆記ID",
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="留言者ID",
    )
    parent_comment_id: Mapped[int | None] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"),
        nullable=True,
        comment="父留言ID；僅能指向頂層留言（不支援巢狀回覆）",
    )
    is_anonymous: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
        comment="是否匿名顯示（仍會記錄真實 user_id，供後台追溯濫用）",
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="留言內容")
