from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.file.models import FileResource
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.file.services import FileService
from app.features.nutrition.models import FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.schemas.food_item_schema import FoodImageBulkSyncResult, FoodImageSyncResult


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

    async def patch_image(self, food_id: int, actor_user_id: int, file: UploadFile) -> FileUploadResponse:
        """設定shared live image，不重新指派既有Fork的image_file_id。"""
        food = await self._get_public_root_for_update(food_id)
        if food.image_file_id is None:
            file_record = await self._attach_new_image_uncommitted(food, actor_user_id, file)
            await self.file_service.commit_or_cleanup(file_record.id, file_record.url)
            return FileUploadResponse.model_validate(file_record)
        file_record, previous_url = await self._replace_image_uncommitted(food.image_file_id, file)
        await self.file_service.commit_or_cleanup(file_record.id, file_record.url)
        await self.file_service.delete_from_disk([previous_url])
        return FileUploadResponse.model_validate(file_record)

    async def sync_empty_forks(self, food_id: int) -> FoodImageSyncResult:
        """把 Public FoodItem 代表圖片（自有檔案與外部網址）補給對應欄位為空的既有 Private Fork。"""
        food = await self._get_public_root(food_id)
        if food.image_file_id is None and food.external_image_url is None:
            raise BusinessError(message="Public FoodItem 尚未設定代表圖片")
        updated_count = await self.food_item_repo.assign_image_to_empty_forks(
            food.id, food.image_file_id, food.external_image_url
        )
        await self.session.commit()
        return FoodImageSyncResult(updated_count=updated_count)

    async def sync_all_empty_forks(self, dry_run: bool) -> FoodImageBulkSyncResult:
        """掃描全部 Public FoodItem，把代表圖片補給欄位為空的 Private Fork；dry_run 僅統計不寫入。"""
        file_count, external_count, fork_count = await self.food_item_repo.count_fork_image_gaps()
        updated_count = fork_count
        if not dry_run and fork_count > 0:
            updated_count = await self.food_item_repo.assign_all_public_images_to_empty_forks()
            await self.session.commit()
        return FoodImageBulkSyncResult(
            dry_run=dry_run,
            file_image_count=file_count,
            external_image_count=external_count,
            updated_count=updated_count,
        )

    async def _attach_new_image_uncommitted(
        self,
        food: FoodItem,
        user_id: int,
        file: UploadFile,
    ) -> FileResource:
        """上傳新檔案並指派給該 FoodItem；只 flush 不 commit，交易邊界交由呼叫端決定
        （供子類別 ManageOwnFoodItemImageUseCase 在同一筆交易內合併「換圖＋同步空 Fork」）。"""
        file_record = await self.file_service._upload_file_uncommitted(user_id=user_id, file=file)
        try:
            await self.food_item_repo.update_instance(food, {"image_file_id": file_record.id})
        except BaseException:
            await self.file_service.cleanup_uncommitted_files([file_record.url])
            raise
        return file_record

    async def _replace_image_uncommitted(self, file_id: int, file: UploadFile) -> tuple[FileResource, str]:
        """原地替換共享 FileResource 的實體內容；只 flush 不 commit，回傳新紀錄與舊 URL。"""
        file_record = await self.file_service.get_file_by_id_for_update(file_id)
        previous_url = await self.file_service._replace_file_uncommitted(file_record, file)
        await self.food_item_repo.touch_by_image_file(file_id)
        return file_record, previous_url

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
