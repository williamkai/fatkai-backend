from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.features.nutrition.models import FoodCategory
from app.features.nutrition.repositories import FoodCategoryRepository
from app.features.nutrition.schemas.food_category_schema import FoodCategoryCreate, FoodCategoryRead, FoodCategoryUpdate

_DUPLICATE_MESSAGE = "分類代碼或名稱已存在"


class FoodCategoryService:
    def __init__(self, session: AsyncSession, food_category_repo: FoodCategoryRepository) -> None:
        self.session = session
        self.food_category_repo = food_category_repo

    async def list_categories(self, *, include_inactive: bool) -> list[FoodCategoryRead]:
        """列出分類；一般使用者只看啟用中，Admin 可含停用。"""
        categories = await self.food_category_repo.list_all(include_inactive=include_inactive)
        return [FoodCategoryRead.model_validate(category) for category in categories]

    async def create_category(self, obj_in: FoodCategoryCreate) -> FoodCategoryRead:
        if await self.food_category_repo.is_code_taken(obj_in.code) or await self.food_category_repo.is_name_taken(
            obj_in.name
        ):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        try:
            category = await self.food_category_repo.create(obj_in.model_dump())
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
            raise
        await self.session.commit()
        return FoodCategoryRead.model_validate(category)

    async def update_category(self, category_id: int, obj_in: FoodCategoryUpdate) -> FoodCategoryRead:
        category = await self._get_or_raise(category_id)
        changes = {k: v for k, v in obj_in.model_dump(exclude_unset=True).items() if getattr(category, k) != v}
        if not changes:
            return FoodCategoryRead.model_validate(category)
        if "name" in changes and await self.food_category_repo.is_name_taken(changes["name"], exclude_id=category_id):
            raise ConflictError(message=_DUPLICATE_MESSAGE)
        try:
            category = await self.food_category_repo.update_instance(category, changes)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                raise ConflictError(message=_DUPLICATE_MESSAGE) from db_err
            raise
        if "name" in changes:
            await self.food_category_repo.touch_foods(category_id)
        await self.session.commit()
        return FoodCategoryRead.model_validate(category)

    async def delete_category(self, category_id: int) -> bool:
        """軟刪除分類；仍有食物使用時拒絕，請改為停用。"""
        await self._get_or_raise(category_id)
        if await self.food_category_repo.is_referenced(category_id):
            raise ConflictError(message="仍有食物使用此分類，無法刪除；請改為停用")
        await self.food_category_repo.soft_delete(category_id)
        await self.session.commit()
        return True

    # ── 私有 ────────────────────────────────────────────────────────────────
    async def _get_or_raise(self, category_id: int) -> FoodCategory:
        if not (category := await self.food_category_repo.get_by_id(category_id)):
            raise NotFoundError(message="找不到該分類")
        return category
