from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.features.coaching.models import (
    CoachingRelationship,
    TrainingProgram,
    TrainingProgramDay,
    TrainingProgramDaySet,
)
from app.features.coaching.repositories import CoachingRelationshipRepository, TrainingProgramRepository
from app.features.coaching.schemas.training_schema import TrainingContentInput
from app.features.coaching.services.training_rows import build_set_rows
from app.utils.date_utils import now_utc

_RELATIONSHIP_NOT_FOUND = "找不到指導關係"


class TrainingProgramService:
    """某段指導關係的週期計畫。所有寫入先鎖關係列（與解除共用鎖序）：解除後不能再寫入。

    含組數的 PUT／PATCH 需先驗 Public Exercise，由 root Use Case 呼叫 uncommitted 入口；刪除自行 commit。
    """

    def __init__(
        self,
        session: AsyncSession,
        program_repo: TrainingProgramRepository,
        relationship_repo: CoachingRelationshipRepository,
    ) -> None:
        self.session = session
        self.program_repo = program_repo
        self.relationship_repo = relationship_repo

    async def delete(self, coach_user_id: int, relationship_id: int) -> bool:
        await self._lock_relationship(coach_user_id, relationship_id)
        program = await self.program_repo.get_active_by_relationship(relationship_id, for_update=True)
        if program is None:
            raise NotFoundError(message="尚未建立週期計畫")
        self._mark_deleted(program)
        await self.program_repo.save()
        await self.session.commit()
        return True

    async def _replace_uncommitted(
        self,
        coach_user_id: int,
        relationship_id: int,
        days: Mapping[int, TrainingContentInput],
    ) -> TrainingProgram:
        """建立或取代整份計畫：舊的軟刪除（先 flush 釋放 partial unique）再建新的；空內容的星期不存列。

        版本號取該關係歷來（含已軟刪）最大值 +1，完全沒有計畫時為 1：不論是取代，
        或「刪除後再建立」，版本都單調遞增，持舊版本的 PATCH 不會誤通過新計畫的比對（ABA）。
        最大值在已鎖定關係列後查詢，與同關係其他寫入串行。
        """
        await self._lock_relationship(coach_user_id, relationship_id)
        existing = await self.program_repo.get_active_by_relationship(relationship_id, for_update=True)
        next_version = await self.program_repo.get_max_version_by_relationship(relationship_id) + 1
        if existing is not None:
            self._mark_deleted(existing)
            await self.program_repo.save()
        program = TrainingProgram(
            relationship_id=relationship_id,
            version=next_version,
            days=[
                self._build_day(weekday, content) for weekday, content in sorted(days.items()) if not content.is_empty
            ],
        )
        return await self.program_repo.add(program)

    async def _patch_uncommitted(
        self,
        coach_user_id: int,
        relationship_id: int,
        expected_version: int,
        days: Mapping[int, TrainingContentInput],
    ) -> TrainingProgram:
        """逐格替換：有內容的星期整格取代，空內容的星期改為休息（刪列）；鎖列後比對版本。"""
        await self._lock_relationship(coach_user_id, relationship_id)
        program = await self.program_repo.get_active_by_relationship(relationship_id, for_update=True)
        if program is None:
            raise NotFoundError(message="尚未建立週期計畫")
        if program.version != expected_version:
            raise ConflictError(message="週期計畫已被修改，請重新載入後再試")
        by_weekday = {day.weekday: day for day in program.days}
        await self._apply_days(program, by_weekday, days)
        program.version += 1
        program.updated_at = now_utc()
        await self.program_repo.save()
        return program

    async def _apply_days(
        self,
        program: TrainingProgram,
        by_weekday: dict[int, TrainingProgramDay],
        days: Mapping[int, TrainingContentInput],
    ) -> None:
        additions: list[TrainingProgramDay] = []
        for weekday, content in sorted(days.items()):
            existing = by_weekday.get(weekday)
            if content.is_empty:
                if existing is not None:
                    program.days.remove(existing)
                continue
            if existing is None:
                additions.append(self._build_day(weekday, content))
                continue
            existing.title = content.title
            existing.note = content.note
            await self.program_repo.replace_day_sets(existing, build_set_rows(TrainingProgramDaySet, content.sets))
        program.days.extend(additions)

    async def _lock_relationship(self, coach_user_id: int, relationship_id: int) -> CoachingRelationship:
        relationship = await self.relationship_repo.get_active_for_coach(
            relationship_id, coach_user_id, for_update=True
        )
        if relationship is None:
            raise NotFoundError(message=_RELATIONSHIP_NOT_FOUND)
        return relationship

    @staticmethod
    def _build_day(weekday: int, content: TrainingContentInput) -> TrainingProgramDay:
        return TrainingProgramDay(
            weekday=weekday,
            title=content.title,
            note=content.note,
            sets=build_set_rows(TrainingProgramDaySet, content.sets),
        )

    @staticmethod
    def _mark_deleted(program: TrainingProgram) -> None:
        now = now_utc()
        program.deleted_at = now
        program.updated_at = now
