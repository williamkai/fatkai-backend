from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, SoftDeleteMixin, TimestampMixin

if TYPE_CHECKING:
    from app.features.file.models import FileResource
    from app.features.user.models import User


class DateLocation(Base, TimestampMixin, SoftDeleteMixin):
    """約會地點庫：host 自行建立維護，可跨多個 DateInvite 重複使用。"""

    __tablename__ = "date_locations"
    __table_args__ = (
        Index("ix_date_locations_host_created", "host_user_id", "created_at"),
        {"comment": "約會地點庫（可跨多個約會任務重複使用）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    host_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="建立者ID",
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="地點名稱")
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="地址")
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="備註")
    image_url: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
        comment="外部圖片網址（與 image_file_id 擇一使用，兩者皆有值時以 image_file_id 為準）",
    )
    image_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("file_resources.id", ondelete="SET NULL"),
        nullable=True,
        comment="已上傳圖片的檔案資源ID（與 image_url 擇一使用）",
    )
    map_url: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
        comment="外部地圖連結（如 Google Maps 分享網址），前端點擊開新分頁，不呼叫任何地圖 API",
    )

    host: Mapped[User] = relationship(lazy="raise")
    image_file: Mapped[FileResource | None] = relationship(lazy="raise")
