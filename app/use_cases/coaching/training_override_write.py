from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.coaching.repositories import (
    CoachingRelationshipRepository,
    TrainingProgramRepository,
    TrainingTemplateRepository,
)
from app.features.coaching.schemas.training_schema import OverrideCreate, OverrideUpdate, TrainingContentInput
from app.features.coaching.services import TrainingOverrideService
from app.features.coaching.services._training_rows import content_from_rows
from app.features.fitness.repositories import ExerciseRepository
from app.use_cases.coaching._training_views import (
    ensure_public_exercises,
    find_program_day,
    load_exercise_info,
    row_exercise_ids,
    to_override_read,
)
from app.use_cases.coaching.schemas import OverrideRead


class TrainingOverrideWriteUseCase:
    """建立／修改特別安排：解析內容來源（直接、模板、計畫某星期）、驗 Public Exercise，再交 Service 寫入。"""

    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        override_service: TrainingOverrideService,
        template_repo: TrainingTemplateRepository,
        program_repo: TrainingProgramRepository,
        relationship_repo: CoachingRelationshipRepository,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.session = session
        self.override_service = override_service
        self.template_repo = template_repo
        self.program_repo = program_repo
        self.relationship_repo = relationship_repo
        self.exercise_repo = exercise_repo

    async def create(self, coach_user_id: int, relationship_id: int, body: OverrideCreate) -> OverrideRead:
        content = await self._resolve_content(coach_user_id, relationship_id, body)
        await ensure_public_exercises(self.exercise_repo, (item.exercise_id for item in content.sets))
        override = await self.override_service._create_uncommitted(
            coach_user_id, relationship_id, body.override_date, content
        )
        await self.session.commit()
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(override.sets))
        return to_override_read(override, infos)

    async def update(self, coach_user_id: int, override_id: int, body: OverrideUpdate) -> OverrideRead:
        if body.content is not None:
            await ensure_public_exercises(self.exercise_repo, (item.exercise_id for item in body.content.sets))
        override = await self.override_service._update_uncommitted(coach_user_id, override_id, body)
        await self.session.commit()
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(override.sets))
        return to_override_read(override, infos)

    async def _resolve_content(
        self,
        coach_user_id: int,
        relationship_id: int,
        body: OverrideCreate,
    ) -> TrainingContentInput:
        if body.content is not None:
            return body.content
        if body.from_template_id is not None:
            templates = await self.template_repo.list_owned_by_ids([body.from_template_id], coach_user_id)
            if not templates:
                raise NotFoundError(message="找不到模板")
            return content_from_rows(templates[0].title, templates[0].note, templates[0].sets)
        return await self._content_from_program(coach_user_id, relationship_id, body.from_program_weekday)

    async def _content_from_program(
        self,
        coach_user_id: int,
        relationship_id: int,
        weekday: int | None,
    ) -> TrainingContentInput:
        """複製目前週期計畫的某個星期；先確認關係授權，沒有該星期格子代表休息（空內容）。"""
        if weekday is None or await self.relationship_repo.get_active_for_coach(relationship_id, coach_user_id) is None:
            raise NotFoundError(message="找不到指導關係")
        program = await self.program_repo.get_active_by_relationship(relationship_id)
        if program is None:
            raise NotFoundError(message="尚未建立週期計畫")
        day = find_program_day(program, weekday)
        if day is None:
            return TrainingContentInput()
        return content_from_rows(day.title, day.note, day.sets)
