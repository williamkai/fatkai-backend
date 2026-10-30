from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, DatabaseError, NotFoundError
from app.database.postgres import safe_constraint_name
from app.features.fitness.models import Exercise
from app.features.fitness.repositories import ExerciseRepository

_CLIENT_UUID_UNIQUE_INDEX = "ix_exercises_client_uuid"


async def fork_exercise(
    session: AsyncSession,
    exercise_repo: ExerciseRepository,
    exercise_id: int,
    user_id: int,
    *,
    client_uuid: UUID | None = None,
) -> Exercise:
    """
    [業務邏輯] 準備使用某個動作前的處理 (Fork 機制)。
    共用邏輯：`WorkoutService`（引用既有動作記錄訓練組數）與 `ExerciseService`（建立全新動作即分支）
    都靠這個函式確保「使用者實際在用的一定是自己的私人 fork」。
    與 Food 模組對齊：不處理原始項目的軟刪除復活（前端不可能傳入已刪除的 ID）。

    `client_uuid` 只在呼叫端要求 fork 具備特定身分時才給（例如 `ExerciseService.create_exercise`
    把使用者送出的 client_uuid 指定給新建的 fork，讓離線重送的冪等查詢能直接命中 fork）；
    預設 `None` 時沿用原本行為，隨機產生一個新的 UUID。
    """
    # 1. 鎖定原始動作，與刪除共用排序以避免FK競態
    original_exercise = await exercise_repo.get_by_id_for_update(record_id=exercise_id)
    if not original_exercise:
        raise NotFoundError(message="找不到該動作項目")

    # 2. 邏輯判斷：如果這已經是「我的」且是「私有的」，直接回傳
    if not original_exercise.is_public and original_exercise.creator_id == user_id:
        return original_exercise

    # 3. 私有動作但不是我的 → 與不存在同回 404（IDOR 防護，且不洩漏 id 存在性）
    if not original_exercise.is_public and original_exercise.creator_id != user_id:
        raise NotFoundError(message="找不到該動作項目")

    # 3. 邏輯判斷：檢查是否已經 Fork 過這個原始動作 (只抓存活狀態)
    existing_fork = await exercise_repo.get_forked_item_for_update(user_id, original_exercise.id)
    if existing_fork:
        return existing_fork

    # 4. 資料複製處理 (Data Clone)
    exercise_data = _clone_exercise_fields(original_exercise, user_id, client_uuid=client_uuid)

    # 5. 呼叫 Repo 建立（SAVEPOINT + UNIQUE 衝突時冪等回傳既有 fork）
    try:
        async with session.begin_nested():
            return await exercise_repo.create(exercise_data)
    except DatabaseError as db_err:
        if isinstance(db_err.__cause__, IntegrityError):
            existing_fork = await exercise_repo.get_forked_item_for_update(user_id, original_exercise.id)
            if existing_fork:
                return existing_fork
            # client_uuid 全表唯一：查無自己的 Fork 且違反的是 client_uuid 索引，代表該值屬於其他 User，回 409 而非 500
            if safe_constraint_name(db_err.__cause__) == _CLIENT_UUID_UNIQUE_INDEX:
                raise ConflictError(message="用戶端識別碼衝突，請重新產生後再試一次。") from db_err
        raise


def _clone_exercise_fields(
    original_exercise: Exercise,
    user_id: int,
    *,
    client_uuid: UUID | None = None,
) -> dict[str, Any]:
    """複製原始動作欄位（排除 identity／稽核／可見性欄位），並覆蓋為新 fork 的業務欄位。"""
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
        "client_uuid",
    }

    exercise_data = {
        column.key: getattr(original_exercise, column.key)
        for column in mapper.columns
        if column.key not in exclude_fields
    }

    exercise_data.update(
        {
            "creator_id": user_id,
            "last_editor_id": user_id,
            "parent_id": original_exercise.id,
            "is_public": False,
            "client_uuid": client_uuid or uuid4(),
        }
    )
    return exercise_data
