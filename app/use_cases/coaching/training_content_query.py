from app.core.exceptions import NotFoundError
from app.features.coaching.repositories import (
    CoachingRelationshipRepository,
    TrainingOverrideRepository,
    TrainingProgramRepository,
    TrainingTemplateRepository,
)
from app.features.fitness.repositories import ExerciseRepository
from app.use_cases.coaching._training_views import (
    load_exercise_info,
    program_ids_of,
    row_exercise_ids,
    to_override_read,
    to_program_read,
    to_template_read,
)
from app.use_cases.coaching.schemas import OverrideRead, ProgramRead, TemplateRead


class TrainingContentQueryUseCase:
    """教練讀取自己的模板、關係的週期計畫與特別安排詳情（附動作顯示資料）；純讀取，不 commit。"""

    def __init__(  # noqa: PLR0913
        self,
        template_repo: TrainingTemplateRepository,
        program_repo: TrainingProgramRepository,
        override_repo: TrainingOverrideRepository,
        relationship_repo: CoachingRelationshipRepository,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.template_repo = template_repo
        self.program_repo = program_repo
        self.override_repo = override_repo
        self.relationship_repo = relationship_repo
        self.exercise_repo = exercise_repo

    async def get_template(self, coach_user_id: int, template_id: int) -> TemplateRead:
        template = await self.template_repo.get_owned(template_id, coach_user_id)
        if template is None:
            raise NotFoundError(message="找不到模板")
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(template.sets))
        return to_template_read(template, infos)

    async def get_program(self, coach_user_id: int, relationship_id: int) -> ProgramRead:
        if await self.relationship_repo.get_active_for_coach(relationship_id, coach_user_id) is None:
            raise NotFoundError(message="找不到指導關係")
        program = await self.program_repo.get_active_by_relationship(relationship_id)
        if program is None:
            raise NotFoundError(message="尚未建立週期計畫")
        infos = await load_exercise_info(self.exercise_repo, program_ids_of(program))
        return to_program_read(program, infos)

    async def get_override(self, coach_user_id: int, override_id: int) -> OverrideRead:
        override = await self.override_repo.get_active_for_coach(override_id, coach_user_id)
        if override is None:
            raise NotFoundError(message="找不到特別安排")
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(override.sets))
        return to_override_read(override, infos)
