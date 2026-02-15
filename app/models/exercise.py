from __future__ import annotations
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, SoftDeleteMixin

if TYPE_CHECKING:
    from .user import User
    from .file_resource import FileResource

class Exercise(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "exercises"
    __table_args__ = (
        UniqueConstraint("name", "part", "original_exercise_id", "type", "user_id", name="uq_exercise_uid"),
        {"comment": "動作資料庫 (支援軟刪除)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_exercise_id: Mapped[int | None] = mapped_column(ForeignKey("exercises.id", ondelete="SET NULL"))

    name: Mapped[str] = mapped_column(String(100), index=True, nullable=False, comment="動作名稱")
    part: Mapped[str | None] = mapped_column(String(50), index=True, comment="部位")
    type: Mapped[str | None] = mapped_column(String(50), comment="類型")
    description: Mapped[str | None] = mapped_column(Text, comment="說明")

    is_public: Mapped[bool] = mapped_column(Boolean, default=True, comment="是否公開")
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, comment="建立者")

    # 關聯
    creator: Mapped["User"] = relationship("User", foreign_keys=[user_id])
    images: Mapped[list["FileResource"]] = relationship(
        "FileResource",
        primaryjoin="and_(foreign(FileResource.resource_id)==Exercise.id, FileResource.resource_type=='exercise')",
        viewonly=True,  # 建議設為唯讀，新增刪除透過 Service 操作 Repository
        lazy="selectin",
        cascade="all, delete-orphan"  # 刪除食物時，順便把圖片紀錄刪掉 (如果要保留圖片則拿掉這行)
    )