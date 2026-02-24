# app/services/workout_service.py
from typing import Any

from app.core.exceptions.types import NotFoundError
from app.models import User, WorkoutSession
from app.repositories import WorkoutSessionRepository, WorkoutSetRepository
from app.schemas.workout_schema import WorkoutSearchParams, WorkoutSessionCreate, WorkoutSessionUpdate
from app.services.exercise_service import ExerciseService


class WorkoutService:
    def __init__(
            self,
            session_repo: WorkoutSessionRepository,
            set_repo: WorkoutSetRepository,
            exercise_service: ExerciseService  # 👈 注入動作服務
    ):
        self.session_repo = session_repo
        self.set_repo = set_repo
        self.exercise_service = exercise_service

    async def create_session(self, user: User, obj_in: WorkoutSessionCreate) -> WorkoutSession:
        """建立訓練場次與組數 (包含自動 Fork 機制)"""

        # 1. 建立主表 (WorkoutSession)
        session_data = obj_in.model_dump(exclude={"sets"})
        session_data["user_id"] = user.id
        new_session = await self.session_repo.create(session_data)

        # 2. 建立從表 (WorkoutSet) 並執行 Wiki Fork 機制
        for set_in in obj_in.sets:
            # 🌟 魔法所在：不管使用者傳來的是公開還是私有動作，
            # 丟給 fork_exercise，它都會穩穩地回傳一個專屬於該用戶的「私有動作實體」
            forked_exercise = await self.exercise_service.fork_exercise(set_in.exercise_id, user)

            set_data = set_in.model_dump()
            set_data["session_id"] = new_session.id
            set_data["exercise_id"] = forked_exercise.id  # 👈 綁定私有動作 ID

            await self.set_repo.create(set_data)

        # 3. 重新撈取完整資料回傳給前端
        return await self.session_repo.get_session_with_details(new_session.id, user.id)

    async def get_session(self, session_id: int, user: User) -> WorkoutSession:
        session = await self.session_repo.get_session_with_details(session_id, user.id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        return session

    async def search_sessions(
        self,
        user: User,
        params: WorkoutSearchParams,
    ) -> dict[str, Any]:
        # 直接透傳給 Repo
        return await self.session_repo.search_user_sessions(
            user_id=user.id,
            **params.model_dump()
            # 這會自動展開成：
            # page=params.page,
            # per_page=params.per_page,
            # start_date=...,
            # keyword=...
        )


    async def update_session(self, session_id: int, user: User, obj_in: WorkoutSessionUpdate) -> WorkoutSession:
        # 1. 取得舊紀錄並驗證是否存在 (get_session 裡面有用 user_id 過濾，自帶權限保護)
        session = await self.get_session(session_id, user)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄或無權限修改")

        # 2. 更新主表 (Session) 基本資料
        # 排除掉 sets，只保留標題、時間等欄位
        update_data = obj_in.model_dump(exclude_unset=True, exclude={"sets"})
        if update_data:
            await self.session_repo.update(session_id, update_data)

        # 3. 處理從表 (Sets) 全量替換
        # 只有當前端明確傳了 sets 時，才執行替換 (這樣前端如果只想改個標題就不會誤刪資料)
        if obj_in.sets is not None:
            # (A) 清空舊組數
            await self.set_repo.delete_by_session_id(session_id)

            # (B) 重建新組數 (包含 Fork 魔法)
            for set_in in obj_in.sets:
                forked_exercise = await self.exercise_service.fork_exercise(set_in.exercise_id, user)

                set_data = set_in.model_dump()
                set_data["session_id"] = session_id
                set_data["exercise_id"] = forked_exercise.id
                await self.set_repo.create(set_data)

        # 4. 重新撈取並回傳完整的最新資料
        return await self.session_repo.get_session_with_details(session_id, user.id)


    async def delete_session(self, session_id: int, user: User) -> bool:
        session = await self.get_session(session_id, user)
        # 刪除 Session 會透過 SQLAlchemy 的 cascade="all, delete-orphan" 自動刪除底下的 Sets
        return await self.session_repo.delete(session.id)
