# app/services/workout_service.py
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import NotFoundError
from app.database.session import transactional
from app.models import User, WorkoutSession
from app.repositories import WorkoutSessionRepository, WorkoutSetRepository
from app.schemas.workout_schema import WorkoutSearchParams, WorkoutSessionCreate, WorkoutSessionUpdate
from app.services.exercise_service import ExerciseService


class WorkoutService:
    def __init__(
        self,
        db: AsyncSession,
        session_repo: WorkoutSessionRepository,
        set_repo: WorkoutSetRepository,
        exercise_service: ExerciseService,
    ):
        self._db = db
        self.session_repo = session_repo
        self.set_repo = set_repo
        self.exercise_service = exercise_service

    async def create_session(self, user: User, obj_in: WorkoutSessionCreate) -> WorkoutSession:
        """建立訓練場次與組數（含自動 Fork 機制），整個建立流程為一個原子操作"""
        async with transactional(self._db):
            session_data = obj_in.model_dump(exclude={"sets"})
            session_data["user_id"] = user.id
            new_session = await self.session_repo.create(session_data)

            for index, set_in in enumerate(obj_in.sets, 1):
                forked_exercise = await self.exercise_service.fork_exercise(set_in.exercise_id, user)

                set_data = set_in.model_dump()
                set_data["session_id"] = new_session.id
                set_data["exercise_id"] = forked_exercise.id
                set_data["set_order"] = index

                await self.set_repo.create(set_data)

            result = await self.session_repo.get_session_with_details(new_session.id, user.id)

        return result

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
            **params.model_dump(),
            # 這會自動展開成：
            # page=params.page,
            # per_page=params.per_page,
            # start_date=...,
            # keyword=...
        )

    async def update_session(self, session_id: int, user: User, obj_in: WorkoutSessionUpdate) -> WorkoutSession:
        await self.get_session(session_id, user)
        update_data = obj_in.model_dump(exclude_unset=True, exclude={"sets"})

        async with transactional(self._db):
            if update_data:
                await self.session_repo.update(session_id, update_data)

            if obj_in.sets is not None:
                # fork_exercise 只做 flush，與後續的 delete + create 共同原子提交
                forked_exercises = []
                for set_in in obj_in.sets:
                    forked_exercise = await self.exercise_service.fork_exercise(set_in.exercise_id, user)
                    forked_exercises.append((set_in, forked_exercise))

                await self.set_repo.delete_by_session_id(session_id)

                for index, (set_in, forked_exercise) in enumerate(forked_exercises, start=1):
                    set_data = set_in.model_dump()
                    set_data["session_id"] = session_id
                    set_data["exercise_id"] = forked_exercise.id
                    set_data["set_order"] = index
                    await self.set_repo.create(set_data)

            result = await self.session_repo.get_session_with_details(session_id, user.id)

        return result

    async def delete_session(self, session_id: int, user: User) -> bool:
        session = await self.get_session(session_id, user)
        return await self.session_repo.delete(session.id)
