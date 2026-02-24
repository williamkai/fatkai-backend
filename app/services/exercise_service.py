# app/services/exercise_service.py
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import inspect

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import Exercise, User
from app.repositories import ExerciseRepository
from app.schemas.exercise_schema import ExerciseCreate, ExerciseSearchParams, ExerciseUpdate


class ExerciseService:
    def __init__(self, exercise_repo: ExerciseRepository):
        self.exercise_repo = exercise_repo

    async def search_exercises(
        self,
        user: User,
        params: ExerciseSearchParams,  # 👈 接收物件
    ) -> dict[str, Any]:
        return await self.exercise_repo.search_exercises(
            user_id=user.id,
            keyword=params.keyword,
            scope=params.scope,
            page=params.page,
            per_page=params.per_page,  # size -> per_page
            sort_by=params.sort_by,    # 新增
            order=params.order         # 新增
        )

    async def get_exercise_by_id(self, exercise_id: int, user: User) -> Exercise:
        exercise = await self.exercise_repo.get_by_id(exercise_id)
        if not exercise:
            raise NotFoundError(message="找不到該動作項目")

        if not exercise.is_public and exercise.creator_id != user.id and user.role_name != "admin":
            raise AccessDeniedError(message="您無權查看此私人動作")

        return exercise

    async def create_exercise(self, user: User, obj_in: ExerciseCreate) -> Exercise:
        if await self.exercise_repo.is_exercise_exists(obj_in.name, obj_in.part, user.id):
            raise ConflictError(message="相同名稱與部位的動作已存在，請勿重複建立。")

        data = obj_in.model_dump()
        data["creator_id"] = user.id
        data["last_editor_id"] = user.id
        data["is_public"] = True
        data["parent_id"] = None

        return await self.exercise_repo.create(data)

    async def update_exercise(self, exercise_id: int, user: User, obj_in: ExerciseUpdate) -> Exercise:
        exercise = await self.get_exercise_by_id(exercise_id, user)

        if exercise.creator_id != user.id and user.role_name != "admin":
            raise AccessDeniedError(message="您無權修改此動作")

        update_data = obj_in.model_dump(exclude_unset=True)
        update_data["last_editor_id"] = user.id

        return await self.exercise_repo.update(exercise_id, update_data)

    async def delete_exercise(self, exercise_id: int, user: User) -> bool:
        """
        [智慧刪除機制]
        1. 檢查權限
        2. 檢查關聯：有紀錄 -> 軟刪除；無紀錄 -> 實體刪除
        """
        exercise = await self.get_exercise_by_id(exercise_id, user)

        # 1. 權限檢查
        if exercise.creator_id != user.id and user.role_name != "admin":
            raise AccessDeniedError(message="您無權刪除此動作")

        # 2. 檢查是否有訓練紀錄關聯了這個動作
        has_deps = await self.exercise_repo.has_dependencies(exercise_id)

        if has_deps:
            # 🛡️ 情境 A：有被用過 -> 執行「軟刪除」以保護歷史紀錄
            await self.exercise_repo.update(exercise_id, {"deleted_at": datetime.now(UTC)})
        else:
            # 🗑️ 情境 B：從未被用過 (例如剛建錯、誤按 Fork) -> 執行「實體刪除」釋放資料庫空間
            # (這裡呼叫的是 BaseRepository 內建的 delete，它會執行真正的 SQL DELETE)
            await self.exercise_repo.delete(exercise_id)

        return True

    async def fork_exercise(self, exercise_id: int, user: User) -> Exercise:
        """
        將公開動作複製為私人動作 (準備加入訓練菜單前的處理)
        """
        try:
            original_exercise = await self.get_exercise_by_id(exercise_id, user)
        except NotFoundError:
            # 🔥 [新增邏輯] 404 救援機制
            # 如果前端傳來的是一個「已刪除的私人動作 ID」，我們在這裡攔截並復活它
            deleted_exercise = await self.exercise_repo.get_by_id_include_deleted(exercise_id)

            # 條件：資料存在 + 確實是刪除狀態 + 是我自己建立的 (防止偷用別人刪除的)
            if (deleted_exercise and
                    deleted_exercise.deleted_at is not None and
                    deleted_exercise.creator_id == user.id):
                # 執行復活 (清空刪除時間)
                return await self.exercise_repo.update(
                    deleted_exercise.id,
                    {"deleted_at": None}
                )

            # 如果真的不存在，或不是我的，那就維持原本的 404 錯誤
            raise

            # 2. (以下維持原本邏輯，處理公開動作的分支...)

            # 如果原本就是私人的且是自己的，直接回傳
        if not original_exercise.is_public and original_exercise.creator_id == user.id:
            return original_exercise

        existing_fork = await self.exercise_repo.get_forked_item_include_deleted(
            user.id,
            original_exercise.id
        )

        if existing_fork:
            # A. 如果找到的分支是「活著的」，直接回傳
            if existing_fork.deleted_at is None:
                return existing_fork

            # B. 🔥 如果找到的分支是「已軟刪除的」，執行「復活 (Restore)」
            # 清空 deleted_at，讓它重新變成可用狀態
            restored_exercise = await self.exercise_repo.update(
                existing_fork.id,
                {"deleted_at": None}
            )
            return restored_exercise

        mapper = inspect(Exercise)
        exclude_fields = {
            "id", "creator_id", "last_editor_id", "parent_id",
            "is_public", "created_at", "updated_at", "deleted_at"
        }

        exercise_data = {}
        for column in mapper.columns:
            key = column.key
            if key not in exclude_fields:
                exercise_data[key] = getattr(original_exercise, key)

        exercise_data.update({
            "creator_id": user.id,
            "last_editor_id": user.id,
            "parent_id": original_exercise.id,
            "is_public": False,
        })

        return await self.exercise_repo.create(exercise_data)
