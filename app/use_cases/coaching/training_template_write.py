from sqlalchemy.ext.asyncio import AsyncSession

from app.features.coaching.schemas.training_schema import TemplateCreate, TemplateUpdate
from app.features.coaching.services import TrainingTemplateService
from app.features.fitness.repositories import ExerciseRepository
from app.use_cases.coaching._training_views import (
    ensure_public_exercises,
    load_exercise_info,
    row_exercise_ids,
    to_template_read,
)
from app.use_cases.coaching.schemas import TemplateRead


class TrainingTemplateWriteUseCase:
    """建立／修改模板：先驗 Public Exercise（fitness），再由 coaching Service 寫入，單次 commit。"""

    def __init__(
        self,
        session: AsyncSession,
        template_service: TrainingTemplateService,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.session = session
        self.template_service = template_service
        self.exercise_repo = exercise_repo

    async def create(self, coach_user_id: int, body: TemplateCreate) -> TemplateRead:
        await ensure_public_exercises(self.exercise_repo, (item.exercise_id for item in body.sets))
        template = await self.template_service._create_uncommitted(coach_user_id, body)
        await self.session.commit()
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(template.sets))
        return to_template_read(template, infos)

    async def update(self, coach_user_id: int, template_id: int, body: TemplateUpdate) -> TemplateRead:
        if body.sets is not None:
            await ensure_public_exercises(self.exercise_repo, (item.exercise_id for item in body.sets))
        template = await self.template_service._update_uncommitted(coach_user_id, template_id, body)
        await self.session.commit()
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(template.sets))
        return to_template_read(template, infos)
