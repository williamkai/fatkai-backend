from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, SyncUUIDMixin, TimestampMixin
from app.shared.constants import NoteVisibility

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.note.models.note_file_attachment import NoteFileAttachment
    from app.features.user.models import User


class Note(Base, TimestampMixin, SoftDeleteMixin, SyncUUIDMixin):
    __tablename__ = "notes"
    __table_args__ = (
        Index("ix_notes_visibility_updated", "visibility", "updated_at"),
        {"comment": "個人筆記表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="使用者ID",
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="標題")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="內容")
    tags: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True, comment="標籤 (JSON 陣列格式)")
    visibility: Mapped[str] = mapped_column(
        String(20),
        default=NoteVisibility.PRIVATE.value,
        server_default=NoteVisibility.PRIVATE.value,
        nullable=False,
        index=True,
        comment="可見性: private | profile | public | pending | rejected",
    )

    user: Mapped[User] = relationship(lazy="raise")
    file_attachments: Mapped[list[NoteFileAttachment]] = relationship(
        back_populates="note",
        cascade="all, delete-orphan",
        lazy="raise",
    )
    images: Mapped[list[FileResource]] = relationship(
        "FileResource",
        secondary="note_file_attachments",
        primaryjoin="Note.id==NoteFileAttachment.note_id",
        secondaryjoin="NoteFileAttachment.file_resource_id==FileResource.id",
        order_by="NoteFileAttachment.sort_order",
        viewonly=True,
        lazy="raise",
    )
