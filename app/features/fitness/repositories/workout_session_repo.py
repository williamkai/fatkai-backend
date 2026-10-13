from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Row, and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, joinedload, noload, selectinload
from sqlalchemy.sql import ColumnElement

from app.features.fitness.models import Exercise, WorkoutSession, WorkoutSet
from app.features.fitness.repositories._loaders import exercise_read_opts
from app.shared.base_repository import BaseRepository
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import LoaderOptions, PaginationResult
from app.utils.sql_local_date import timestamptz_to_tpe_calendar_date


@dataclass(frozen=True, slots=True)
class WorkoutFilterMetadataRow:
    title: str | None
    exercise_id: int
    exercise_name: str
    exercise_part: str | None
    exercise_type: str | None


@dataclass(frozen=True, slots=True)
class WorkoutDashboardRow:
    record_date: date
    exercise_id: int
    exercise_name: str
    exercise_part: str | None
    session_id: int
    session_start_time: datetime
    set_id: int
    set_order: int
    weight: Decimal
    reps: int
    rpe: Decimal | None


class WorkoutSessionRepository(BaseRepository[WorkoutSession]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=WorkoutSession, db=db)

    async def get_session_with_details(
        self, session_id: int, user_id: int, *, include_deleted: bool = False
    ) -> WorkoutSession | None:
        """獲取包含組數與動作名稱的完整訓練紀錄；include_deleted 供冪等重送回傳 tombstone。"""
        stmt = (
            select(self.model)
            .where(self.model.id == session_id, self.model.user_id == user_id)
            .options(*self._session_detail_opts())
            .execution_options(populate_existing=True)
        )
        if not include_deleted:
            stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_session_with_details_for_update(self, session_id: int, user_id: int) -> WorkoutSession | None:
        """鎖定owner-scoped Session並載入fresh aggregate。"""
        stmt = (
            select(self.model)
            .where(self.model.id == session_id, self.model.user_id == user_id)
            .with_for_update()
            .options(*self._session_detail_opts())
            .execution_options(populate_existing=True)
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_user_and_client_uuid(self, user_id: int, client_uuid: UUID) -> WorkoutSession | None:
        """依 owner 查詢 client_uuid，供離線同步冪等建立使用（重送同一筆時回傳既有資源）。
        刻意包含已刪除列：client_uuid 為全表唯一，重送已刪除資源的建立請求時回傳該 tombstone，
        由客戶端下次 pull 套用刪除（L-B20-01）。
        """
        stmt = select(self.model).where(self.model.user_id == user_id, self.model.client_uuid == client_uuid)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def list_changed_since(
        self,
        user_id: int,
        since: datetime | None,
        after_id: int | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[WorkoutSession]:
        """
        [PWA 本地鏡像同步] 依 updated_at 游標分頁查詢異動的訓練場次（含當下的 sets）。
        Session 連同其 sets 視為單一不可切分的同步單位，不對 WorkoutSet 做逐筆同步。
        """
        return await self._list_changed_since(
            self.model.user_id == user_id,
            since=since,
            after_id=after_id,
            page=page,
            per_page=per_page,
            options=self._session_detail_opts(),
        )

    async def get_latest_updated_at(self, user_id: int) -> datetime | None:
        """[PWA 同步檢查點] 這個使用者的 WorkoutSession 最新 updated_at。"""
        return await self._latest_changed_at(self.model.user_id == user_id)

    async def get_filter_metadata(
        self, user_id: int, start_date: date, end_date: date
    ) -> list[WorkoutFilterMetadataRow]:
        """取得指定期間內實際存在訓練紀錄的過濾器清單"""
        start_day = self._start_tpe_calendar_date()

        stmt = (
            select(
                self.model.title,
                Exercise.id.label("exercise_id"),
                Exercise.name.label("exercise_name"),
                Exercise.part.label("exercise_part"),
                Exercise.exercise_type.label("exercise_type"),
            )
            .join(WorkoutSet, self.model.id == WorkoutSet.session_id)
            .join(Exercise, WorkoutSet.exercise_id == Exercise.id)
            .where(
                self.model.user_id == user_id,
                start_day >= start_date,
                start_day <= end_date,
            )
            .distinct()
        )
        stmt = self._filter_not_deleted(stmt)
        result = await self.db.execute(stmt)
        return [
            WorkoutFilterMetadataRow(
                title=row.title,
                exercise_id=row.exercise_id,
                exercise_name=row.exercise_name,
                exercise_part=row.exercise_part,
                exercise_type=row.exercise_type,
            )
            for row in result.fetchall()
        ]

    async def search_user_sessions(  # noqa: PLR0913
        self,
        user_id: int,
        page: int,
        per_page: int,
        start_date: date | None = None,
        end_date: date | None = None,
        keyword: str | None = None,
    ) -> PaginationResult[WorkoutSession]:
        """查詢使用者的歷史訓練紀錄"""

        stmt = select(self.model).where(self.model.user_id == user_id).options(*self._session_detail_opts())
        start_day = self._start_tpe_calendar_date()
        if start_date:
            stmt = stmt.where(start_day >= start_date)
        if end_date:
            stmt = stmt.where(start_day <= end_date)
        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            stmt = stmt.where(
                or_(
                    self.model.title.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                    self.model.note.ilike(pattern, escape=LIKE_ESCAPE_CHAR),
                )
            )

        stmt = stmt.order_by(desc(self.model.start_time), desc(self.model.id))
        stmt = self._filter_not_deleted(stmt)
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def get_dashboard_flat_data(  # noqa: PLR0913
        self,
        user_id: int,
        start_date: date,
        end_date: date,
        session_titles: list[str] | None = None,
        exercise_parts: list[str] | None = None,
        exercise_ids: list[int] | None = None,
        min_weight_thresholds: dict[int, Decimal] | None = None,
    ) -> list[WorkoutDashboardRow]:
        """獲取儀表板所需的扁平訓練細節資料 (純資料庫操作，無外部 Schema 依賴)"""

        start_day = self._start_tpe_calendar_date()

        stmt = (
            select(*self._dashboard_columns(start_day))
            .join(WorkoutSet, self.model.id == WorkoutSet.session_id)
            .join(Exercise, WorkoutSet.exercise_id == Exercise.id)
            .where(
                self.model.user_id == user_id,
                start_day >= start_date,
                start_day <= end_date,
            )
        )
        stmt = self._filter_not_deleted(stmt)
        stmt = stmt.where(
            *self._dashboard_filter_conditions(session_titles, exercise_parts, exercise_ids, min_weight_thresholds)
        )

        # 依照 部位 -> 動作 -> 日期 -> 組數 排序
        stmt = stmt.order_by(
            Exercise.part,
            Exercise.id,
            start_day,
            self.model.start_time,
            self.model.id,
            WorkoutSet.set_order,
            WorkoutSet.id,
        )

        result = await self.db.execute(stmt)
        return [self._to_dashboard_row(row) for row in result.fetchall()]

    # ── 私有 ────────────────────────────────────────────────────────────────
    def _dashboard_columns(
        self, start_day: ColumnElement[date]
    ) -> tuple[ColumnElement[Any] | InstrumentedAttribute[Any], ...]:
        """儀表板扁平資料列的欄位清單；順序需與 `_to_dashboard_row` 對應。"""
        return (
            start_day.label("record_date"),
            Exercise.id.label("exercise_id"),
            Exercise.name.label("exercise_name"),
            Exercise.part.label("exercise_part"),
            self.model.id.label("session_id"),
            self.model.start_time.label("session_start_time"),
            WorkoutSet.id.label("set_id"),
            WorkoutSet.set_order,
            WorkoutSet.weight,
            WorkoutSet.reps,
            WorkoutSet.rpe,
        )

    @staticmethod
    def _dashboard_filter_conditions(
        session_titles: list[str] | None,
        exercise_parts: list[str] | None,
        exercise_ids: list[int] | None,
        min_weight_thresholds: dict[int, Decimal] | None,
    ) -> list[ColumnElement[bool]]:
        """儀表板篩選：巨觀條件（場次標題／部位／動作）與自訂暖身重量排除。"""
        conditions: list[ColumnElement[bool]] = []
        if session_titles:
            conditions.append(WorkoutSession.title.in_(session_titles))
        if exercise_parts:
            conditions.append(Exercise.part.in_(exercise_parts))
        if exercise_ids:
            conditions.append(Exercise.id.in_(exercise_ids))
        if min_weight_thresholds:
            # 有設定門檻的動作只保留達標的組；未設定門檻的動作全部保留
            threshold_conditions = [
                and_(Exercise.id == ex_id, WorkoutSet.weight >= min_w) for ex_id, min_w in min_weight_thresholds.items()
            ]
            conditions.append(or_(*threshold_conditions, Exercise.id.not_in(list(min_weight_thresholds))))
        return conditions

    @staticmethod
    def _to_dashboard_row(row: Row[Any]) -> WorkoutDashboardRow:
        return WorkoutDashboardRow(
            record_date=row.record_date,
            exercise_id=row.exercise_id,
            exercise_name=row.exercise_name,
            exercise_part=row.exercise_part,
            session_id=row.session_id,
            session_start_time=row.session_start_time,
            set_id=row.set_id,
            set_order=row.set_order,
            weight=row.weight,
            reps=row.reps,
            rpe=row.rpe,
        )

    @staticmethod
    def _session_detail_opts() -> LoaderOptions:
        return (
            noload(WorkoutSession.user),
            selectinload(WorkoutSession.sets).options(
                noload(WorkoutSet.session),
                joinedload(WorkoutSet.exercise).options(*exercise_read_opts()),
            ),
        )

    def _start_tpe_calendar_date(self) -> ColumnElement[date]:
        """訓練開始時間在台北時區的曆日（與列表 start_date/end_date 語意一致）。"""
        return timestamptz_to_tpe_calendar_date(self.model.start_time)
