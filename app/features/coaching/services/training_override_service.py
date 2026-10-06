from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.coaching.models import TrainingOverride, TrainingOverrideSet
from app.features.coaching.repositories import CoachingRelationshipRepository, TrainingOverrideRepository
from app.features.coaching.schemas.training_schema import (
    OverrideListParams,
    OverrideSummaryRead,
    OverrideUpdate,
    TrainingContentInput,
)
from app.features.coaching.services._training_rows import build_set_rows
from app.shared.base_schema import PageData
from app.utils.date_utils import now_utc, today_tpe

_RELATIONSHIP_NOT_FOUND = "找不到指導關係"
_DATE_CONFLICT_MESSAGE = "這一天已經有特別安排"


class TrainingOverrideService:
    """特別安排：某段關係某個臺北曆日，整天取代週期計畫。日期只能設在今天以後；已過期的不可修改（可刪除）。"""

    def __init__(
        self,
        session: AsyncSession,
        override_repo: TrainingOverrideRepository,
        relationship_repo: CoachingRelationshipRepository,
    ) -> None:
        self.session = session
        self.override_repo = override_repo
        self.relationship_repo = relationship_repo

    async def list_overrides(
        self,
        coach_user_id: int,
        relationship_id: int,
        params: OverrideListParams,
    ) -> PageData[OverrideSummaryRead]:
        if await self.relationship_repo.get_active_for_coach(relationship_id, coach_user_id) is None:
            raise NotFoundError(message=_RELATIONSHIP_NOT_FOUND)
        page_result = await self.override_repo.paginate_by_relationship(
            relationship_id,
            from_date=params.from_date,
            page=params.page,
            per_page=params.per_page,
        )
        counts = await self.override_repo.count_sets_by_override_ids([item.id for item in page_result.items])
        items = [
            OverrideSummaryRead(
                id=item.id,
                relationship_id=item.relationship_id,
                override_date=item.override_date,
                title=item.title,
                note=item.note,
                set_count=counts.get(item.id, 0),
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in page_result.items
        ]
        return PageData.from_pagination(page_result, items)

    async def delete(self, coach_user_id: int, override_id: int) -> bool:
        override = await self.override_repo.get_active_for_coach(override_id, coach_user_id, for_update=True)
        if override is None:
            raise NotFoundError(message="找不到特別安排")
        now = now_utc()
        override.deleted_at = now
        override.updated_at = now
        await self.override_repo.save()
        await self.session.commit()
        return True

    async def _create_uncommitted(
        self,
        coach_user_id: int,
        relationship_id: int,
        override_date: date,
        content: TrainingContentInput,
    ) -> TrainingOverride:
        relationship = await self.relationship_repo.get_active_for_coach(
            relationship_id, coach_user_id, for_update=True
        )
        if relationship is None:
            raise NotFoundError(message=_RELATIONSHIP_NOT_FOUND)
        self._ensure_not_past(override_date)
        if await self.override_repo.get_active_by_relationship_and_date(relationship_id, override_date):
            raise ConflictError(message=_DATE_CONFLICT_MESSAGE)
        override = TrainingOverride(
            relationship_id=relationship_id,
            override_date=override_date,
            title=content.title,
            note=content.note,
            sets=build_set_rows(TrainingOverrideSet, content.sets),
        )
        try:
            # savepoint：同一日期並行建立撞 partial unique index 時，轉成 409
            async with self.session.begin_nested():
                return await self.override_repo.add(override)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DATE_CONFLICT_MESSAGE) from db_err
            raise

    async def _update_uncommitted(
        self,
        coach_user_id: int,
        override_id: int,
        body: OverrideUpdate,
    ) -> TrainingOverride:
        override = await self.override_repo.get_active_for_coach(override_id, coach_user_id, for_update=True)
        if override is None:
            raise NotFoundError(message="找不到特別安排")
        if override.override_date < today_tpe():
            raise BusinessError(message="已過期的特別安排不可修改")
        await self._apply_date(override, body.override_date)
        try:
            # savepoint 涵蓋改日期與換組數的所有 flush：並行搶同一日期時，唯一索引衝突不論在哪一次 flush 發生都轉成 409
            async with self.session.begin_nested():
                await self._write_content(override, body)
        except (DatabaseError, IntegrityError) as db_err:
            # 進入 savepoint 時的 autoflush 會送出已改的日期，其 IntegrityError 不經 Repository 包裝，兩種形式都要處理
            if isinstance(db_err, IntegrityError) or isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DATE_CONFLICT_MESSAGE) from db_err
            raise
        return override

    async def _write_content(self, override: TrainingOverride, body: OverrideUpdate) -> None:
        if body.content is not None:
            override.title = body.content.title
            override.note = body.content.note
            await self.override_repo.replace_sets(override, build_set_rows(TrainingOverrideSet, body.content.sets))
        override.updated_at = now_utc()
        await self.override_repo.save()

    async def _apply_date(self, override: TrainingOverride, new_date: date | None) -> None:
        if new_date is None or new_date == override.override_date:
            return
        self._ensure_not_past(new_date)
        if await self.override_repo.get_active_by_relationship_and_date(override.relationship_id, new_date):
            raise ConflictError(message=_DATE_CONFLICT_MESSAGE)
        override.override_date = new_date

    @staticmethod
    def _ensure_not_past(override_date: date) -> None:
        if override_date < today_tpe():
            raise BusinessError(message="特別安排日期須為今天以後")
