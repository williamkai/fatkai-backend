from datetime import UTC, datetime
from typing import Any

from sqlalchemy import inspect

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import Exercise, User
from app.repositories import ExerciseRepository
from app.schemas.exercise_schema import ExerciseCreate, ExerciseSearchParams, ExerciseUpdate


class ExerciseService:
    def __init__(self, exercise_repo: ExerciseRepository) -> None:
        self.exercise_repo = exercise_repo

    async def search_exercises(self, user: User, params: ExerciseSearchParams) -> dict[str, Any]:
        return await self.exercise_repo.search_exercises(
            user_id=user.id,
            keyword=params.keyword,
            scope=params.scope.value,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
        )

    async def get_exercise_by_id(self, exercise_id: int, user: User) -> Exercise:
        exercise = await self.exercise_repo.get_by_id(record_id=exercise_id)
        if not exercise:
            raise NotFoundError(message="找不到該動作項目")

        if not exercise.is_public and exercise.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權查看此私人動作")

        return exercise

    async def create_exercise(self, user: User, obj_in: ExerciseCreate) -> Exercise:
        if await self.exercise_repo.is_exercise_exists(name=obj_in.name, part=obj_in.part, user_id=user.id):
            raise ConflictError(message="相同名稱與部位的動作已存在，請勿重複建立。")

        data = obj_in.model_dump()
        data["creator_id"] = user.id
        data["last_editor_id"] = user.id
        data["is_public"] = True
        data["parent_id"] = None

        return await self.exercise_repo.create(data)

    async def update_exercise(self, exercise_id: int, user: User, obj_in: ExerciseUpdate) -> Exercise:
        """
        [公開項目編輯策略 - Wiki 協作模式]
        公開動作（is_public=True）允許任何登入用戶修改內容，類似 Wiki 協作編輯。
        修改時記錄 last_editor_id 保留編輯軌跡，但不轉移所有權。
        刪除權限仍僅限建立者／Admin，防止他人誤刪公共資源。
        ※ 此為刻意設計，非權限漏洞。
        """
        exercise = await self.get_exercise_by_id(exercise_id, user)

        if not exercise.is_public and exercise.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權修改此動作")

        update_data = obj_in.model_dump(exclude_unset=True)
        update_data["last_editor_id"] = user.id

        return await self.exercise_repo.update(exercise_id, update_data)

    async def delete_exercise(self, exercise_id: int, user: User) -> bool:
        """
        [智慧刪除機制]
        有訓練紀錄關聯 → 軟刪除（保護歷史）
        從未使用過 → 實體刪除（釋放空間）
        """
        exercise = await self.get_exercise_by_id(exercise_id, user)

        if exercise.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權刪除此動作")

        has_deps = await self.exercise_repo.has_dependencies(exercise_id)

        if has_deps:
            await self.exercise_repo.update(exercise_id, {"deleted_at": datetime.now(UTC)})
        else:
            await self.exercise_repo.delete(exercise_id)

        return True

    async def fork_exercise(self, exercise_id: int, user: User) -> Exercise:
        """將公開動作複製為私人動作"""
        try:
            original_exercise = await self.get_exercise_by_id(exercise_id, user)
        except NotFoundError:
            # 404 救援：嘗試復活已軟刪除的私人動作
            deleted_exercise = await self.exercise_repo.get_by_id_include_deleted(record_id=exercise_id)

            if deleted_exercise and deleted_exercise.deleted_at is not None and deleted_exercise.creator_id == user.id:
                return await self.exercise_repo.update(deleted_exercise.id, {"deleted_at": None})

            raise

        if not original_exercise.is_public and original_exercise.creator_id == user.id:
            return original_exercise

        existing_fork = await self.exercise_repo.get_forked_item_include_deleted(user.id, original_exercise.id)

        if existing_fork:
            if existing_fork.deleted_at is None:
                return existing_fork
            # 軟刪除的 fork → 復活
            return await self.exercise_repo.update(existing_fork.id, {"deleted_at": None})

        mapper = inspect(Exercise)
        exclude_fields = {
            "id",
            "creator_id",
            "last_editor_id",
            "parent_id",
            "is_public",
            "created_at",
            "updated_at",
            "deleted_at",
        }

        exercise_data = {
            column.key: getattr(original_exercise, column.key)
            for column in mapper.columns
            if column.key not in exclude_fields
        }
        exercise_data.update(
            {
                "creator_id": user.id,
                "last_editor_id": user.id,
                "parent_id": original_exercise.id,
                "is_public": False,
            }
        )

        return await self.exercise_repo.create(exercise_data)
