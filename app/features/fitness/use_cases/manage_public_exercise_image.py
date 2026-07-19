from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, NotFoundError
from app.features.file.schemas.file_schema import FileUploadResponse
from app.features.file.services import FileService
from app.features.fitness.models import Exercise
from app.features.fitness.repositories import ExerciseRepository
from app.features.fitness.schemas.exercise_schema import ExerciseImageSyncResult


class ManagePublicExerciseImageUseCase:
    def __init__(
        self,
        session: AsyncSession,
        exercise_repo: ExerciseRepository,
        file_service: FileService,
    ) -> None:
        self.session = session
        self.exercise_repo = exercise_repo
        self.file_service = file_service

    async def patch_image(self, exercise_id: int, admin_user_id: int, file: UploadFile) -> FileUploadResponse:
        """設定shared live image，不重新指派既有Fork的image_file_id。"""
        exercise = await self._get_public_root_for_update(exercise_id)
        if exercise.image_file_id is None:
            return await self._attach_new_image(exercise, admin_user_id, file)
        return await self._replace_image(exercise.image_file_id, file)

    async def sync_empty_forks(self, exercise_id: int) -> ExerciseImageSyncResult:
        """把 Public Exercise 代表圖片指派給圖片為空的既有 Private Fork。"""
        exercise = await self._get_public_root(exercise_id)
        if exercise.image_file_id is None:
            raise BusinessError(message="Public Exercise 尚未設定代表圖片")
        updated_count = await self.exercise_repo.assign_image_to_empty_forks(exercise.id, exercise.image_file_id)
        await self.session.commit()
        return ExerciseImageSyncResult(updated_count=updated_count)

    async def _attach_new_image(
        self,
        exercise: Exercise,
        admin_user_id: int,
        file: UploadFile,
    ) -> FileUploadResponse:
        file_record = await self.file_service._upload_file_uncommitted(user_id=admin_user_id, file=file)
        try:
            await self.exercise_repo.update_instance(exercise, {"image_file_id": file_record.id})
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

    async def _get_public_root_for_update(self, exercise_id: int) -> Exercise:
        exercise = await self.exercise_repo.get_by_id_for_update(exercise_id)
        return self._validate_public_root(exercise)

    async def _get_public_root(self, exercise_id: int) -> Exercise:
        exercise = await self.exercise_repo.get_by_id(exercise_id)
        return self._validate_public_root(exercise)

    @staticmethod
    def _validate_public_root(exercise: Exercise | None) -> Exercise:
        if not exercise:
            raise NotFoundError(message="找不到該動作項目")
        if not exercise.is_public or exercise.parent_id is not None:
            raise BusinessError(message="僅能管理 Public Exercise 的代表圖片")
        return exercise
