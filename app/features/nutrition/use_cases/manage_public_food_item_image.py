from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.file.services import FileService
from app.features.nutrition.models import FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.schemas.food_item_schema import FoodImageSyncResult


class ManagePublicFoodItemImageUseCase:
    def __init__(
        self,
        session: AsyncSession,
        food_item_repo: FoodItemRepository,
        file_service: FileService,
    ) -> None:
        self.session = session
        self.food_item_repo = food_item_repo
        self.file_service = file_service

    async def patch_image(self, food_id: int, admin_user_id: int, file: UploadFile) -> FileUploadResponse:
        """設定shared live image，不重新指派既有Fork的image_file_id。"""
        food = await self._get_public_root_for_update(food_id)
        if food.image_file_id is None:
            return await self._attach_new_image(food, admin_user_id, file)
        return await self._replace_image(food.image_file_id, file)

    async def sync_empty_forks(self, food_id: int) -> FoodImageSyncResult:
        """把 Public FoodItem 代表圖片指派給圖片為空的既有 Private Fork。"""
        food = await self._get_public_root(food_id)
        if food.image_file_id is None:
            raise BusinessError(message="Public FoodItem 尚未設定代表圖片")
        updated_count = await self.food_item_repo.assign_image_to_empty_forks(food.id, food.image_file_id)
        await self.session.commit()
        return FoodImageSyncResult(updated_count=updated_count)

    async def _attach_new_image(
        self,
        food: FoodItem,
        admin_user_id: int,
        file: UploadFile,
    ) -> FileUploadResponse:
        file_record = await self.file_service._upload_file_uncommitted(user_id=admin_user_id, file=file)
        try:
            await self.food_item_repo.update_instance(food, {"image_file_id": file_record.id})
        except BaseException:
            await self.file_service.cleanup_uncommitted_files([file_record.url])
            raise
        try:
            await self.session.commit()
        except Exception:
            await self.file_service.cleanup_uncommitted_files([file_record.url])
            raise
        return FileUploadResponse.model_validate(file_record)

    async def _replace_image(self, file_id: int, file: UploadFile) -> FileUploadResponse:
        file_record = await self.file_service.get_file_by_id_for_update(file_id)
        previous_url = await self.file_service._replace_file_uncommitted(file_record, file)
        try:
            await self.session.commit()
        except Exception:
            await self.file_service.cleanup_uncommitted_files([file_record.url])
            raise
        await self.file_service.delete_from_disk([previous_url])
        return FileUploadResponse.model_validate(file_record)

    async def _get_public_root_for_update(self, food_id: int) -> FoodItem:
        food = await self.food_item_repo.get_by_id_for_update(food_id)
        return self._validate_public_root(food)

    async def _get_public_root(self, food_id: int) -> FoodItem:
        food = await self.food_item_repo.get_by_id(food_id)
        return self._validate_public_root(food)

    @staticmethod
    def _validate_public_root(food: FoodItem | None) -> FoodItem:
        if not food:
            raise NotFoundError(message="找不到該食物項目")
        if not food.is_public or food.parent_id is not None:
            raise BusinessError(message="僅能管理 Public FoodItem 的代表圖片")
        return food
