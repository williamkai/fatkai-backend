from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
from app.database.postgres import safe_constraint_name
from app.features.fitness.models import Exercise
from app.features.fitness.repositories import ExerciseRepository, WorkoutSessionRepository, WorkoutSetRepository
from app.features.fitness.schemas.workout_schema import (
    WorkoutSearchParams,
    WorkoutSessionCreate,
    WorkoutSessionRead,
    WorkoutSessionSyncRead,
    WorkoutSessionUpdate,
    WorkoutSetCreate,
    WorkoutSyncParams,
)
from app.features.fitness.utils import fork_exercise
from app.shared.base_schema import PageData
from app.shared.numeric import decimal_round, to_decimal
from app.utils.date_utils import now_utc

_SET_CLIENT_UUID_UNIQUE_INDEX = "ix_workout_sets_client_uuid"


class WorkoutService:
    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        workout_session_repo: WorkoutSessionRepository,
        workout_set_repo: WorkoutSetRepository,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.session = session
        self.workout_session_repo = workout_session_repo
        self.workout_set_repo = workout_set_repo
        self.exercise_repo = exercise_repo

    async def create_session(self, user_id: int, obj_in: WorkoutSessionCreate) -> WorkoutSessionRead:
        """建立訓練場次與組數（含自動 Fork 機制），整個建立流程為一個原子操作"""
        # 離線同步冪等鍵：重送同一個 client_uuid（例如網路不確定是否已送達）直接回傳既有資源，
        # 不重跑 sets 的 Fork+建立迴圈 —— Session 連同底下 sets 視為單一不可切分的同步單位，
        # 逐筆 set 沒有獨立的冪等身分（update_session 更新時整包刪除重建，set 的 server id 本來就不穩定）。
        existing = await self.workout_session_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
        if existing:
            return await self._read_idempotent_replay(existing.id, user_id)

        session_data = obj_in.model_dump(exclude={"sets"})
        session_data["user_id"] = user_id
        session_data.setdefault("client_uuid", obj_in.client_uuid)
        try:
            async with self.session.begin_nested():
                new_session = await self.workout_session_repo.create(session_data)
        except DatabaseError as db_err:
            if isinstance(db_err.__cause__, IntegrityError):
                # workout_sessions 除了 client_uuid 沒有其他唯一約束，IntegrityError 只可能是 race。
                raced = await self.workout_session_repo.get_by_user_and_client_uuid(user_id, obj_in.client_uuid)
                if raced:
                    return await self._read_idempotent_replay(raced.id, user_id)
                # 同 owner 查無：這個 client_uuid 屬於其他 User（全表唯一），回 typed 409 而非 500
                raise ConflictError(message="用戶端識別碼衝突，請重新產生後再試一次。") from db_err
            raise

        forked_by_id = await self._fork_exercises_in_lock_order(user_id, obj_in.sets)
        for index, set_in in enumerate(obj_in.sets, 1):
            forked_exercise = forked_by_id[set_in.exercise_id]

            set_data = set_in.model_dump()
            set_data["session_id"] = new_session.id
            set_data["exercise_id"] = forked_exercise.id
            set_data["set_order"] = index
            self._normalize_set_data(set_data)

            await self._create_set_or_conflict(set_data)
        workout_session_obj = await self.workout_session_repo.get_session_with_details(new_session.id, user_id)
        if not workout_session_obj:
            raise NotFoundError(message="找不到該健身紀錄")
        result = WorkoutSessionRead.model_validate(workout_session_obj)
        await self.session.commit()
        return result

    async def sync_sessions(self, user_id: int, params: WorkoutSyncParams) -> PageData[WorkoutSessionSyncRead]:
        """[PWA 本地鏡像] 依 updated_at 游標回傳異動的訓練場次（含當下 sets、含已刪除），供裝置分頁追上伺服器狀態。"""
        page_session_data = await self.workout_session_repo.list_changed_since(
            user_id=user_id,
            since=params.since,
            after_id=params.after_id,
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(
            page_session_data,
            [WorkoutSessionSyncRead.model_validate(m) for m in page_session_data.items],
        )

    async def get_session(self, session_id: int, user_id: int) -> WorkoutSessionRead:
        session = await self.workout_session_repo.get_session_with_details(session_id, user_id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        return WorkoutSessionRead.model_validate(session)

    async def search_sessions(
        self,
        user_id: int,
        params: WorkoutSearchParams,
    ) -> PageData[WorkoutSessionRead]:
        page_workout_session_data = await self.workout_session_repo.search_user_sessions(
            user_id=user_id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
            keyword=params.keyword,
        )
        return PageData.from_pagination(
            page_workout_session_data,
            [WorkoutSessionRead.model_validate(m) for m in page_workout_session_data.items],
        )

    async def update_session(self, session_id: int, user_id: int, obj_in: WorkoutSessionUpdate) -> WorkoutSessionRead:
        session = await self.workout_session_repo.get_session_with_details_for_update(session_id, user_id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        update_data = obj_in.model_dump(exclude_unset=True, exclude={"sets"})
        self._validate_time_range(
            update_data.get("start_time", session.start_time),
            update_data.get("end_time", session.end_time),
        )

        if update_data:
            await self.workout_session_repo.update_instance(session, update_data)
        elif obj_in.sets is not None:
            # 只改 sets、沒有任何 session 純量欄位變動時，也要讓 updated_at 前進，
            # 否則 PWA 本地鏡像的 since 游標會漏掉「只改 sets」這種異動。
            await self.workout_session_repo.update_instance(session, {"updated_at": now_utc()})

        if obj_in.sets is not None:
            # fork_exercise 只做 flush，與後續的 delete + create 共同原子提交
            forked_by_id = await self._fork_exercises_in_lock_order(user_id, obj_in.sets)
            forked_exercises = [(set_in, forked_by_id[set_in.exercise_id]) for set_in in obj_in.sets]

            await self.workout_set_repo.delete_by_session_id(session_id)

            for index, (set_in, forked_exercise) in enumerate(forked_exercises, start=1):
                set_data = set_in.model_dump()
                set_data["session_id"] = session_id
                set_data["exercise_id"] = forked_exercise.id
                set_data["set_order"] = index
                self._normalize_set_data(set_data)
                await self._create_set_or_conflict(set_data)
        updated_session = await self.workout_session_repo.get_session_with_details(session_id, user_id)
        if not updated_session:
            raise NotFoundError(message="更新後無法獲取紀錄")
        result = WorkoutSessionRead.model_validate(updated_session)
        await self.session.commit()
        return result

    async def delete_session(self, session_id: int, user_id: int) -> bool:
        session = await self.workout_session_repo.get_session_with_details(session_id, user_id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        deleted = await self.workout_session_repo.soft_delete(session_id)
        if not deleted:
            raise NotFoundError(message="找不到該訓練紀錄")
        await self.workout_set_repo.soft_delete_by_session_id(session_id)
        await self.session.commit()
        return True

    async def _read_idempotent_replay(self, session_id: int, user_id: int) -> WorkoutSessionRead:
        """client_uuid 重送或競態時回傳既有場次（含已刪除的 tombstone）。"""
        details = await self.workout_session_repo.get_session_with_details(session_id, user_id, include_deleted=True)
        if not details:
            raise NotFoundError(message="找不到該健身紀錄")
        return WorkoutSessionRead.model_validate(details)

    async def _fork_exercises_in_lock_order(
        self, user_id: int, sets: Sequence[WorkoutSetCreate]
    ) -> dict[int, Exercise]:
        """依遞增 id 對不重複的動作逐一 fork；fork 會鎖 Public Exercise 列，固定順序避免並行交易互相死結。"""
        return {
            exercise_id: await fork_exercise(self.session, self.exercise_repo, exercise_id, user_id)
            for exercise_id in sorted({set_in.exercise_id for set_in in sets})
        }

    async def _create_set_or_conflict(self, set_data: dict[str, Any]) -> None:
        """寫入單一 set；set 的 client_uuid 全表唯一（含 tombstone、他人資料），撞鍵回 typed 409。
        不吞其他 DB 錯誤；例外向上傳遞，由 get_db 回滾整筆請求。"""
        try:
            await self.workout_set_repo.create(set_data)
        except DatabaseError as db_err:
            if (
                isinstance(db_err.__cause__, IntegrityError)
                and safe_constraint_name(db_err.__cause__) == _SET_CLIENT_UUID_UNIQUE_INDEX
            ):
                raise ConflictError(message="組數的用戶端識別碼衝突，請重新產生後再試一次。") from db_err
            raise

    def _normalize_set_data(self, set_data: dict[str, Any]) -> None:
        """寫入前正規化重量與 RPE 小數位（對齊 workout_sets Numeric）。"""
        if "weight" in set_data:
            set_data["weight"] = decimal_round(to_decimal(set_data["weight"]), 2)
        if set_data.get("rpe") is not None:
            set_data["rpe"] = decimal_round(to_decimal(set_data["rpe"]), 1)

    @staticmethod
    def _validate_time_range(start_time: datetime, end_time: datetime | None) -> None:
        if end_time is not None and end_time < start_time:
            raise BusinessError(message="結束時間不可早於開始時間")
