from datetime import UTC, datetime

from sqlalchemy import inspect

from app.core.exceptions.types import AccessDeniedError, ConflictError, NotFoundError
from app.models import Exercise, User
from app.repositories import ExerciseRepository, UserRepository
from app.schemas.base import PageData
from app.schemas.exercise_schema import ExerciseCreate, ExerciseRead, ExerciseSearchParams, ExerciseUpdate


class ExerciseService:
    def __init__(
        self,
        exercise_repo: ExerciseRepository,
        user_repo: UserRepository,
    ) -> None:
        self.exercise_repo = exercise_repo
        self.user_repo = user_repo

    async def _get_authorized_exercises(self, exercise_id: int, user: User) -> Exercise:
        """[內部共用] 取得動作 ORM 實例並驗證權限"""
        exercise = await self.exercise_repo.get_by_id(record_id=exercise_id)
        if not exercise:
            raise NotFoundError(message="找不到該動作項目")

        if not exercise.is_public and exercise.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權查看或修改此私人動作")

        return exercise

    async def search_exercises(self, user_uuid: str, params: ExerciseSearchParams) -> PageData[ExerciseRead]:
        user = await self.user_repo.get_by_uuid(user_uuid)
        page_exercise_data = await self.exercise_repo.search_exercises(
            user_id=user.id,
            keyword=params.keyword,
            scope=params.scope.value,
            page=params.page,
            per_page=params.per_page,
            sort_by=params.sort_by,
            order=params.order,
        )

        return PageData[ExerciseRead](
            items=[ExerciseRead.model_validate(m) for m in page_exercise_data.items],
            total=page_exercise_data.total,
            page=page_exercise_data.page,
            per_page=page_exercise_data.per_page,
            total_pages=page_exercise_data.total_pages,
        )

    async def get_exercise_by_id(self, exercise_id: int, user_uuid: str) -> ExerciseRead:
        user = await self.user_repo.get_by_uuid(user_uuid)
        exercise = await self._get_authorized_exercises(exercise_id, user)

        return ExerciseRead.model_validate(exercise)

    async def create_exercise(self, user_uuid: str, obj_in: ExerciseCreate) -> ExerciseRead:
        user = await self.user_repo.get_by_uuid(user_uuid)
        if await self.exercise_repo.is_exercise_exists(name=obj_in.name, part=obj_in.part, user_id=user.id):
            raise ConflictError(message="相同名稱與部位的動作已存在，請勿重複建立。")

        data = obj_in.model_dump()
        data["creator_id"] = user.id
        data["last_editor_id"] = user.id
        data["is_public"] = True
        data["parent_id"] = None
        exercise_obj = await self.exercise_repo.create(data)
        return ExerciseRead.model_validate(exercise_obj)

    async def update_exercise(self, exercise_id: int, user_uuid: str, obj_in: ExerciseUpdate) -> ExerciseRead:
        """
        [公開項目編輯策略 - Wiki 協作模式]
        公開動作（is_public=True）允許任何登入用戶修改內容，類似 Wiki 協作編輯。
        修改時記錄 last_editor_id 保留編輯軌跡，但不轉移所有權。
        刪除權限仍僅限建立者／Admin，防止他人誤刪公共資源。
        ※ 此為刻意設計，非權限漏洞。
        """
        user = await self.user_repo.get_by_uuid(user_uuid)
        exercise = await self._get_authorized_exercises(exercise_id, user)

        update_data = obj_in.model_dump(exclude_unset=True)
        actual_updates = {k: v for k, v in update_data.items() if getattr(exercise, k, None) != v}

        if not actual_updates:
            return ExerciseRead.model_validate(exercise)

        actual_updates["last_editor_id"] = user.id
        updated_exercise = await self.exercise_repo.update(exercise_id, update_data)
        return ExerciseRead.model_validate(updated_exercise)

    async def delete_exercise(self, exercise_id: int, user_uuid: str) -> bool:
        """
        [智慧刪除機制]
        有訓練紀錄關聯 → 軟刪除（保護歷史）
        從未使用過 → 實體刪除（釋放空間）
        """
        user = await self.user_repo.get_by_uuid(user_uuid)
        exercise = await self.exercise_repo.get_by_id(record_id=exercise_id)
        if not exercise:
            raise NotFoundError(message="找不到該動作項目")

        if exercise.creator_id != user.id and not user.is_admin:
            raise AccessDeniedError(message="您無權刪除此動作")

        has_deps = await self.exercise_repo.has_dependencies(exercise_id)

        if has_deps:
            await self.exercise_repo.update(exercise_id, {"deleted_at": datetime.now(UTC)})
        else:
            await self.exercise_repo.delete(exercise_id)

        return True

    async def fork_exercise(self, exercise_id: int, user_uuid: str) -> Exercise:
        """
        [業務邏輯] 準備將動作加入訓練紀錄前的處理 (Fork 機制)
        與 Food 模組對齊：不處理原始項目的軟刪除復活（前端不可能傳入已刪除的 ID）。
        """
        user = await self.user_repo.get_by_uuid(user_uuid)

        # 1. 取得原始動作 (只抓存活狀態)
        original_exercise = await self.exercise_repo.get_by_id(record_id=exercise_id)
        if not original_exercise:
            raise NotFoundError(message="找不到該動作項目")

        # 2. 邏輯判斷：如果這已經是「我的」且是「私有的」，直接回傳
        if not original_exercise.is_public and original_exercise.creator_id == user.id:
            return original_exercise

        # 3. 邏輯判斷：檢查是否已經 Fork 過這個原始動作 (只抓存活狀態)
        existing_fork = await self.exercise_repo.get_forked_item(user.id, original_exercise.id)
        if existing_fork:
            return existing_fork

        # 4. 資料複製處理 (Data Clone)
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

        # 5. 覆蓋關鍵業務欄位
        exercise_data.update(
            {
                "creator_id": user.id,
                "last_editor_id": user.id,
                "parent_id": original_exercise.id,
                "is_public": False,
            }
        )

        # 6. 呼叫 Repo 建立
        return await self.exercise_repo.create(exercise_data)
