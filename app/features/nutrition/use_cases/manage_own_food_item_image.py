from fastapi import UploadFile

from app.core.exceptions import AccessDeniedError, NotFoundError
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.nutrition.models import FoodItem
from app.features.nutrition.use_cases.manage_public_food_item_image import ManagePublicFoodItemImageUseCase


class ManageOwnFoodItemImageUseCase(ManagePublicFoodItemImageUseCase):
    """一般使用者（開通 FOOD_LIB + FILES 模組即可，見 require_module）的食物代表圖片管理入口：

    - 目標是 Public 根項目：食物庫是共筆 wiki，任何開通模組的使用者都能維護代表圖片，不限
      建立者。沿用與 Admin 相同的「原地替換共享 FileResource」邏輯，並在同一筆交易內自動
      同步給圖片為空的既有 Fork（比照 Admin 的 sync-forks，這裡不需要使用者另外呼叫一支 API）。
    - 目標是使用者自己的 Fork：改成指向自己上傳的全新 FileResource，不覆寫公開根與其他使用者
      仍在共用的那個共享 FileResource（見 docs/decisions/known-design-decisions.md #35）。
    """

    async def patch_image(
        self,
        food_id: int,
        user_id: int,
        file: UploadFile,
        *,
        is_admin: bool = False,
    ) -> FileUploadResponse:
        food = await self.food_item_repo.get_by_id_for_update(food_id)
        if food is None:
            raise NotFoundError(message="找不到該食物項目")

        if food.parent_id is None:
            return await self._patch_public_root_image(food, user_id, file)
        return await self._patch_own_fork_image(food, user_id, file, is_admin=is_admin)

    async def _patch_public_root_image(
        self,
        food: FoodItem,
        user_id: int,
        file: UploadFile,
    ) -> FileUploadResponse:
        food = self._validate_public_root(food)
        previous_url: str | None = None
        if food.image_file_id is None:
            file_record = await self._attach_new_image_uncommitted(food, user_id, file)
        else:
            file_record, previous_url = await self._replace_image_uncommitted(food.image_file_id, file)

        try:
            await self.food_item_repo.assign_image_to_empty_forks(food.id, file_record.id)
        except BaseException:
            # 這一步失敗會整筆交易 rollback，file_record 這個 DB row（新建立或剛被改過 url 的既有
            # row）在 rollback 後就不會再指向這次寫入磁碟的實體檔案；commit_or_cleanup 的清理邏輯
            # 只覆蓋它自己那次 commit 失敗，涵蓋不到這裡，必須額外補償，否則留下永遠沒有 DB row
            # 可指認、purge_orphans 也掃不到的孤兒檔案。
            await self.file_service.cleanup_uncommitted_files([file_record.url])
            raise
        await self.file_service.commit_or_cleanup(file_record.id, file_record.url)
        if previous_url is not None:
            await self.file_service.delete_from_disk([previous_url])
        return FileUploadResponse.model_validate(file_record)

    async def _patch_own_fork_image(
        self,
        food: FoodItem,
        user_id: int,
        file: UploadFile,
        *,
        is_admin: bool = False,
    ) -> FileUploadResponse:
        # 比照 exercise_service.py／food_item_service.py 的 ownership 檢查慣例：admin 一律放行，
        # 維持全站權限判斷一致。
        if food.creator_id != user_id and not is_admin:
            raise AccessDeniedError(message="只能管理自己 Fork 的代表圖片")

        file_record = await self._attach_new_image_uncommitted(food, user_id, file)
        await self.file_service.commit_or_cleanup(file_record.id, file_record.url)
        return FileUploadResponse.model_validate(file_record)
