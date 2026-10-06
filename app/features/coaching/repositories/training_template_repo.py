from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.coaching.models import TrainingTemplate, TrainingTemplateSet
from app.features.coaching.repositories._training_sets import replace_collection
from app.shared.base_repository import BaseRepository
from app.shared.sql_like import LIKE_ESCAPE_CHAR, escape_like
from app.shared.types import PaginationResult


class TrainingTemplateRepository(BaseRepository[TrainingTemplate]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=TrainingTemplate, db=db)

    async def get_owned(
        self,
        template_id: int,
        coach_user_id: int,
        *,
        for_update: bool = False,
    ) -> TrainingTemplate | None:
        """Owner-scope：只回傳該教練自己、未刪除的模板，連同組數。"""
        stmt = (
            select(self.model)
            .where(
                self.model.id == template_id,
                self.model.coach_user_id == coach_user_id,
                self.model.deleted_at.is_(None),
            )
            .options(selectinload(self.model.sets))
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return (await self.db.execute(stmt)).scalars().first()

    async def list_owned_by_ids(self, template_ids: list[int], coach_user_id: int) -> list[TrainingTemplate]:
        """批次取得該教練自己、未刪除的模板（含組數），供計畫／特別安排的 from_template 複製使用。"""
        if not template_ids:
            return []
        stmt = (
            select(self.model)
            .where(
                self.model.id.in_(template_ids),
                self.model.coach_user_id == coach_user_id,
                self.model.deleted_at.is_(None),
            )
            .options(selectinload(self.model.sets))
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def paginate_by_coach(
        self,
        coach_user_id: int,
        *,
        keyword: str | None,
        page: int,
        per_page: int,
    ) -> PaginationResult[TrainingTemplate]:
        stmt = select(self.model).where(self.model.coach_user_id == coach_user_id, self.model.deleted_at.is_(None))
        if keyword:
            stmt = stmt.where(self.model.title.ilike(f"%{escape_like(keyword)}%", escape=LIKE_ESCAPE_CHAR))
        stmt = stmt.order_by(self.model.updated_at.desc(), self.model.id.desc())
        return await self._paginate(stmt, page=page, per_page=per_page)

    async def count_sets_by_template_ids(self, template_ids: list[int]) -> dict[int, int]:
        """批次統計各模板的組數，避免列表逐筆查。"""
        if not template_ids:
            return {}
        stmt = (
            select(TrainingTemplateSet.template_id, func.count(TrainingTemplateSet.id))
            .where(TrainingTemplateSet.template_id.in_(template_ids))
            .group_by(TrainingTemplateSet.template_id)
        )
        return {template_id: count for template_id, count in (await self.db.execute(stmt)).all()}

    async def add(self, template: TrainingTemplate) -> TrainingTemplate:
        """新增含組數的模板；只 refresh 時間欄位，不碰 lazy="raise" 的關聯。"""
        await self._save_to_db(instances=template)
        await self.db.refresh(template, attribute_names=["created_at", "updated_at"])
        return template

    async def replace_sets(self, template: TrainingTemplate, new_sets: list[TrainingTemplateSet]) -> None:
        await replace_collection(self.db, template.sets, new_sets)

    async def save(self, template: TrainingTemplate) -> None:
        """寫入已修改的欄位（呼叫端須自行明確設定 updated_at，避免 onupdate 讓屬性過期）。"""
        await self._save_to_db()
