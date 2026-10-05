from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.features.coaching.models import TrainingTemplate, TrainingTemplateSet
from app.features.coaching.repositories import TrainingTemplateRepository
from app.features.coaching.schemas.training_schema import (
    TemplateListParams,
    TemplateSummaryRead,
    TemplateUpdate,
    TrainingContentInput,
)
from app.features.coaching.services._training_rows import build_set_rows
from app.shared.base_schema import PageData
from app.utils.date_utils import now_utc


class TrainingTemplateService:
    """教練的模板庫：列表與刪除各自 commit；含組數的建立／修改需先驗 Public Exercise，由 root Use Case 組合。"""

    def __init__(self, session: AsyncSession, template_repo: TrainingTemplateRepository) -> None:
        self.session = session
        self.template_repo = template_repo

    async def list_templates(
        self,
        coach_user_id: int,
        params: TemplateListParams,
    ) -> PageData[TemplateSummaryRead]:
        page_result = await self.template_repo.paginate_by_coach(
            coach_user_id,
            keyword=params.keyword,
            page=params.page,
            per_page=params.per_page,
        )
        counts = await self.template_repo.count_sets_by_template_ids([item.id for item in page_result.items])
        items = [
            TemplateSummaryRead(
                id=item.id,
                title=item.title,
                note=item.note,
                version=item.version,
                set_count=counts.get(item.id, 0),
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in page_result.items
        ]
        return PageData.from_pagination(page_result, items)

    async def delete(self, coach_user_id: int, template_id: int) -> bool:
        """軟刪除；已複製到計畫或特別安排的內容是快照，不受影響，所以無須刪除保護。"""
        template = await self.template_repo.get_owned(template_id, coach_user_id, for_update=True)
        if template is None:
            raise NotFoundError(message="找不到模板")
        now = now_utc()
        template.deleted_at = now
        template.updated_at = now
        await self.template_repo.save(template)
        await self.session.commit()
        return True

    async def _create_uncommitted(self, coach_user_id: int, content: TrainingContentInput) -> TrainingTemplate:
        template = TrainingTemplate(
            coach_user_id=coach_user_id,
            title=content.title,
            note=content.note,
            version=1,
            sets=build_set_rows(TrainingTemplateSet, content.sets),
        )
        return await self.template_repo.add(template)

    async def _update_uncommitted(
        self,
        coach_user_id: int,
        template_id: int,
        body: TemplateUpdate,
    ) -> TrainingTemplate:
        """鎖列後比對內容版本；有帶的欄位才改，sets 帶了就全量替換。"""
        template = await self.template_repo.get_owned(template_id, coach_user_id, for_update=True)
        if template is None:
            raise NotFoundError(message="找不到模板")
        if template.version != body.expected_version:
            raise ConflictError(message="模板已被修改，請重新載入後再試")
        fields_set = body.model_fields_set
        if "title" in fields_set:
            template.title = body.title
        if "note" in fields_set:
            template.note = body.note
        if body.sets is not None:
            await self.template_repo.replace_sets(template, build_set_rows(TrainingTemplateSet, body.sets))
        template.version += 1
        template.updated_at = now_utc()
        await self.template_repo.save(template)
        return template
