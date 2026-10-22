from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.coaching.models import TrainingProgram, TrainingProgramDay, TrainingProgramDaySet
from app.features.coaching.repositories._training_sets import replace_collection
from app.shared.base_repository import BaseRepository
from app.shared.types import LoaderOptions


class TrainingProgramRepository(BaseRepository[TrainingProgram]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=TrainingProgram, db=db)

    async def get_active_by_relationship(
        self,
        relationship_id: int,
        *,
        for_update: bool = False,
    ) -> TrainingProgram | None:
        """該關係目前啟用中的計畫（含每天與組數）；呼叫端須先確認關係授權。"""
        stmt = (
            select(self.model)
            .where(self.model.relationship_id == relationship_id, self.model.deleted_at.is_(None))
            .options(*self._full_opts())
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def get_max_version_by_relationship(self, relationship_id: int) -> int:
        """該關係歷來（含已軟刪）計畫的最大版本號，沒有任何計畫時為 0。

        須在已鎖定關係列的交易內呼叫，才能與同關係的其他寫入串行。
        """
        conditions = [self.model.relationship_id == relationship_id]
        stmt = select(func.max(self.model.version)).where(*conditions)
        return (await self.db.execute(stmt)).scalar_one_or_none() or 0

    async def list_active_by_relationship_ids(self, relationship_ids: list[int]) -> list[TrainingProgram]:
        """批次載入多段關係的啟用中計畫，供學員 my-training 使用。"""
        if not relationship_ids:
            return []
        stmt = (
            select(self.model)
            .where(self.model.relationship_id.in_(relationship_ids), self.model.deleted_at.is_(None))
            .options(*self._full_opts())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def add(self, program: TrainingProgram) -> TrainingProgram:
        await self._save_to_db(instances=program)
        await self.db.refresh(program, attribute_names=["created_at", "updated_at"])
        return program

    async def replace_day_sets(self, day: TrainingProgramDay, new_sets: list[TrainingProgramDaySet]) -> None:
        await replace_collection(self.db, day.sets, new_sets)

    async def save(self) -> None:
        """寫入已修改的欄位（呼叫端須自行明確設定 updated_at）。"""
        await self._save_to_db()

    @staticmethod
    def _full_opts() -> LoaderOptions:
        return (selectinload(TrainingProgram.days).selectinload(TrainingProgramDay.sets),)
