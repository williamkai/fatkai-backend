from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, SoftDeleteMixin, TimestampMixin
from app.shared.constants import MealSessionStatus, MealType
from app.utils.date_utils import now_utc


class MealSession(Base, TimestampMixin, SoftDeleteMixin):
    """訂購餐次：餐廳在指定供餐日提供的一餐，承載餐次收單截止與可取餐區間（issue #18）。

    「取餐在供餐日當天（台北時間）」與「截止晚於現在」只在 Service 檢查：
    前者要換算台北時間，後者要和現在比較，都不適合放進 CHECK。
    """

    __tablename__ = "restaurant_meal_sessions"
    __table_args__ = (
        CheckConstraint(
            "meal_type IN ('breakfast', 'lunch', 'dinner', 'snack')",
            name="ck_restaurant_meal_session_meal_type",
        ),
        CheckConstraint(
            "status IN ('draft', 'published', 'closed', 'cancelled')",
            name="ck_restaurant_meal_session_status",
        ),
        CheckConstraint(
            "order_cutoff_at <= pickup_start_at",
            name="ck_restaurant_meal_session_cutoff_not_after_pickup",
        ),
        CheckConstraint(
            "pickup_start_at < pickup_end_at",
            name="ck_restaurant_meal_session_pickup_window",
        ),
        # 已取消或已刪除的餐次不占位，同一供餐日＋餐別可以再建立（issue #18 規則 2）
        Index(
            "uq_restaurant_meal_session_slot",
            "service_date",
            "meal_type",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND status <> 'cancelled'"),
        ),
        {"comment": "訂購餐次：餐廳在指定供餐日提供的一餐；接單中由狀態與收單截止於讀取時推導"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主鍵ID")
    service_date: Mapped[date] = mapped_column(Date, nullable=False, index=True, comment="供餐日 (台北曆日)")
    meal_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment=f"餐別 ({'/'.join(m.value for m in MealType)})",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=MealSessionStatus.DRAFT.value,
        server_default=MealSessionStatus.DRAFT.value,
        nullable=False,
        comment=f"狀態 ({'/'.join(s.value for s in MealSessionStatus)})",
    )
    order_cutoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, comment="餐次收單截止 (最晚付款完成時間)"
    )
    pickup_start_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, comment="可取餐區間開始 (自動 DietLog 的 record_at 取此值)"
    )
    pickup_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, comment="可取餐區間結束")

    @property
    def is_accepting_orders(self) -> bool:
        """接單中：已發布且現在早於收單截止；不存狀態，讀取當下推導（設計稿 3.1）。"""
        return self.status == MealSessionStatus.PUBLISHED and now_utc() < self.order_cutoff_at
