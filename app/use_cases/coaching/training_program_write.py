from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.coaching.models import TrainingProgram
from app.features.coaching.repositories import TrainingTemplateRepository
from app.features.coaching.schemas.training_schema import (
    ProgramDayInput,
    ProgramPatch,
    ProgramReplace,
    TrainingContentInput,
)
from app.features.coaching.services import TrainingProgramService
from app.features.coaching.services._training_rows import content_from_rows
from app.features.fitness.repositories import ExerciseRepository
from app.use_cases.coaching._training_views import (
    ensure_public_exercises,
    load_exercise_info,
    program_ids_of,
    to_program_read,
)
from app.use_cases.coaching.schemas import ProgramRead


class TrainingProgramWriteUseCase:
    """建立／取代／逐格修改週期計畫：解析 from_template（複製快照）、驗 Public Exercise，再交 Service 寫入。"""

    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        program_service: TrainingProgramService,
        template_repo: TrainingTemplateRepository,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.session = session
        self.program_service = program_service
        self.template_repo = template_repo
        self.exercise_repo = exercise_repo

    async def replace(self, coach_user_id: int, relationship_id: int, body: ProgramReplace) -> ProgramRead:
        days = await self._resolve_days(coach_user_id, body.days)
        program = await self.program_service._replace_uncommitted(coach_user_id, relationship_id, days)
        await self.session.commit()
        return await self._to_read(program)

    async def patch(self, coach_user_id: int, relationship_id: int, body: ProgramPatch) -> ProgramRead:
        days = await self._resolve_days(coach_user_id, body.days)
        program = await self.program_service._patch_uncommitted(
            coach_user_id, relationship_id, body.expected_version, days
        )
        await self.session.commit()
        return await self._to_read(program)

    async def _resolve_days(
        self,
        coach_user_id: int,
        days: list[ProgramDayInput],
    ) -> dict[int, TrainingContentInput]:
        """把每個星期的來源（直接內容或模板快照）解析成內容，並一次驗證所有動作。"""
        template_ids = sorted({day.from_template_id for day in days if day.from_template_id is not None})
        templates = {item.id: item for item in await self.template_repo.list_owned_by_ids(template_ids, coach_user_id)}
        resolved: dict[int, TrainingContentInput] = {}
        for day in days:
            if day.from_template_id is None:
                resolved[day.weekday] = day.content or TrainingContentInput()
                continue
            template = templates.get(day.from_template_id)
            if template is None:
                raise NotFoundError(message="找不到模板")
            resolved[day.weekday] = content_from_rows(template.title, template.note, template.sets)
        await ensure_public_exercises(
            self.exercise_repo,
            (item.exercise_id for content in resolved.values() for item in content.sets),
        )
        return resolved

    async def _to_read(self, program: TrainingProgram) -> ProgramRead:
        infos = await load_exercise_info(self.exercise_repo, program_ids_of(program))
        return to_program_read(program, infos)
