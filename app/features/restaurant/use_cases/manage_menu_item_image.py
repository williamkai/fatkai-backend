from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.file.models import FileResource
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.file.services import FileService
from app.features.restaurant.constants import MENU_ITEM_NOT_FOUND_MESSAGE
from app.features.restaurant.models import MenuItem
from app.features.restaurant.repositories import MenuItemRepository
from app.utils.date_utils import now_utc


class ManageMenuItemImageUseCase:
    def __init__(
        self,
        session: AsyncSession,
        menu_item_repo: MenuItemRepository,
        file_service: FileService,
    ) -> None:
        self.session = session
        self.menu_item_repo = menu_item_repo
        self.file_service = file_service

    async def patch_image(self, menu_item_id: int, actor_user_id: int, file: UploadFile) -> FileUploadResponse:
        """鎖定 Menu Item 後上傳或原地替換代表圖片；成功提交後才刪除舊檔。"""
        menu_item = await self.menu_item_repo.get_by_id_for_update(menu_item_id)
        if menu_item is None:
            raise NotFoundError(message=MENU_ITEM_NOT_FOUND_MESSAGE)
        if menu_item.image_file_id is None:
            file_record = await self._attach_new_image_uncommitted(menu_item, actor_user_id, file)
            await self.file_service.commit_or_cleanup(file_record.id, file_record.url)
            return FileUploadResponse.model_validate(file_record)
        file_record, previous_url = await self._replace_image_uncommitted(menu_item, menu_item.image_file_id, file)
        await self.file_service.commit_or_cleanup(file_record.id, file_record.url)
        await self.file_service.delete_from_disk([previous_url])
        return FileUploadResponse.model_validate(file_record)

    async def _attach_new_image_uncommitted(
        self,
        menu_item: MenuItem,
        user_id: int,
        file: UploadFile,
    ) -> FileResource:
        """上傳新檔並指派給 Menu Item；只 flush，失敗時補償清理新檔。"""
        file_record = await self.file_service._upload_file_uncommitted(user_id=user_id, file=file)
        file_url = file_record.url
        try:
            await self.menu_item_repo.update_instance(
                menu_item, {"image_file_id": file_record.id, "updated_at": now_utc()}
            )
        except BaseException:
            await self.file_service.cleanup_uncommitted_files([file_url])
            raise
        return file_record

    async def _replace_image_uncommitted(
        self, menu_item: MenuItem, file_id: int, file: UploadFile
    ) -> tuple[FileResource, str]:
        """保留 FileResource ID 並替換內容，更新菜色修改時間；只 flush 不 commit。"""
        file_record = await self.file_service.get_file_by_id_for_update(file_id)
        previous_url = await self.file_service._replace_file_uncommitted(file_record, file)
        file_url = file_record.url
        try:
            await self.menu_item_repo.update_instance(menu_item, {"updated_at": now_utc()})
        except BaseException:
            await self.file_service.cleanup_uncommitted_files([file_url])
            raise
        return file_record, previous_url
