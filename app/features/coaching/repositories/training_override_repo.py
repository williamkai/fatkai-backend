from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.coaching.models import CoachingRelationship, TrainingOverride, TrainingOverrideSet
from app.features.coaching.repositories._training_sets import replace_collection
from app.shared.base_repository import BaseRepository
from app.shared.types import PaginationResult


class TrainingOverrideRepository(BaseRepository[TrainingOverride]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=TrainingOverride, db=db)

    async def get_active_for_coach(
        self,
        override_id: int,
        coach_user_id: int,
        *,
        for_update: bool = False,
    ) -> TrainingOverride | None:
        """Owner-scope：特別安排必須屬於「請求者擔任教練且尚未解除」的關係。"""
        stmt = (
            select(self.model)
            .join(CoachingRelationship, CoachingRelationship.id == self.model.relationship_id)
            .where(
                self.model.id == override_id,
                self.model.deleted_at.is_(None),
                CoachingRelationship.coach_user_id == coach_user_id,
                CoachingRelationship.ended_at.is_(None),
            )
            .options(selectinload(self.model.sets))
        )
        if for_update:
            stmt = stmt.with_for_update(of=self.model).execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def get_active_by_relationship_and_date(
        self,
        relationship_id: int,
        override_date: date,
    ) -> TrainingOverride | None:
        stmt = select(self.model).where(
            self.model.relationship_id == relationship_id,
            self.model.override_date == override_date,
            self.model.deleted_at.is_(None),
        )
        return (await self.db.execute(stmt)).scalars().first()

    async def paginate_by_relationship(
        self,
        relationship_id: int,
        *,
        from_date: date | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[TrainingOverride]:
        stmt = select(self.model).where(self.model.relationship_id == relationship_id, self.model.deleted_at.is_(None))
        if from_date is not None:
            stmt = stmt.where(self.model.override_date >= from_date)
        stmt = stmt.order_by(self.model.override_date.asc(), self.model.id.asc())
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def list_active_by_relationships_and_dates(
        self,
        relationship_ids: list[int],
        dates: list[date],
    ) -> list[TrainingOverride]:
        """批次載入多段關係在指定日期的特別安排（含組數），供學員 my-training 使用。"""
        if not relationship_ids or not dates:
            return []
        stmt = (
            select(self.model)
            .where(
                self.model.relationship_id.in_(relationship_ids),
                self.model.override_date.in_(dates),
                self.model.deleted_at.is_(None),
            )
            .options(selectinload(self.model.sets))
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def count_sets_by_override_ids(self, override_ids: list[int]) -> dict[int, int]:
        if not override_ids:
            return {}
        stmt = (
            select(TrainingOverrideSet.override_id, func.count(TrainingOverrideSet.id))
            .where(TrainingOverrideSet.override_id.in_(override_ids))
            .group_by(TrainingOverrideSet.override_id)
        )
        return {override_id: count for override_id, count in (await self.db.execute(stmt)).all()}

    async def add(self, override: TrainingOverride) -> TrainingOverride:
        await self._save_to_db(instances=override)
        await self.db.refresh(override, attribute_names=["created_at", "updated_at"])
        return override

    async def replace_sets(self, override: TrainingOverride, new_sets: list[TrainingOverrideSet]) -> None:
        await replace_collection(self.db, override.sets, new_sets)

    async def save(self) -> None:
        """寫入已修改的欄位（呼叫端須自行明確設定 updated_at）。"""
        await self._save_to_db()
