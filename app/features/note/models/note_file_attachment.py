from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.note.models import Note


class NoteFileAttachment(Base, TimestampMixin):
    __tablename__ = "note_file_attachments"
    __table_args__ = (
        UniqueConstraint("note_id", "file_resource_id", name="uq_note_file_attachment_note_file"),
        Index("ix_note_file_attachment_note_order", "note_id", "sort_order"),
        Index("ix_note_file_attachment_file", "file_resource_id"),
        {"comment": "筆記圖片關聯表（目前狀態，不記錄操作歷史）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    note_id: Mapped[int] = mapped_column(
        ForeignKey("notes.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="筆記ID",
    )
    file_resource_id: Mapped[int] = mapped_column(
        ForeignKey("file_resources.id"),
        index=True,
        nullable=False,
        comment="檔案資源ID",
    )
    sort_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
        comment="圖片在筆記內容中首次出現的順序",
    )

    note: Mapped[Note] = relationship("Note", back_populates="file_attachments", lazy="raise")
    file_resource: Mapped[FileResource] = relationship("FileResource", lazy="raise")
