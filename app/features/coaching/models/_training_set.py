from __future__ import annotations

from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.features.coaching.constants import TRAINING_NOTE_MAX_LENGTH


class TrainingSetMixin:
    """課表中「一組目標」的共用欄位；模板、計畫某天、特別安排各自一張子表，欄位相同。

    欄位對齊 WorkoutSet，但這是「目標」不是「實際成果」：匯入時由前端轉成學員可編輯的預填組。
    exercise_id 只能是 Public Exercise（由 Use Case 驗證）；動作一律軟刪除，所以 RESTRICT 不會觸發，
    讀取時要標示動作是否仍可用。
    """

    set_order: Mapped[int] = mapped_column(Integer, nullable=False, comment="組數順序（同一容器內唯一）")
    reps: Mapped[int] = mapped_column(Integer, nullable=False, comment="目標次數")
    weight: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True, comment="目標重量 (kg)")
    rpe: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True, comment="目標 RPE (1-10)")
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="目標組間休息秒數")
    note: Mapped[str | None] = mapped_column(String(TRAINING_NOTE_MAX_LENGTH), nullable=True, comment="這一組的備註")

    @declared_attr
    @classmethod
    def exercise_id(cls) -> Mapped[int]:
        return mapped_column(
            ForeignKey("exercises.id", ondelete="RESTRICT"),
            index=True,
            nullable=False,
            comment="動作ID（只能是 Public Exercise）",
        )


def training_set_checks(prefix: str) -> tuple[CheckConstraint, ...]:
    """每張組數子表共用的 CHECK；prefix 讓三張表的約束名稱不衝突。"""
    return (
        CheckConstraint("reps > 0", name=f"ck_{prefix}_reps_positive"),
        CheckConstraint("weight IS NULL OR weight >= 0", name=f"ck_{prefix}_weight_non_negative"),
        CheckConstraint("rpe IS NULL OR (rpe >= 1 AND rpe <= 10)", name=f"ck_{prefix}_rpe_range"),
        CheckConstraint("rest_seconds IS NULL OR rest_seconds >= 0", name=f"ck_{prefix}_rest_non_negative"),
        CheckConstraint("set_order >= 1", name=f"ck_{prefix}_set_order_positive"),
    )
