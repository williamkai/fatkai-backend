# app/services/workout_service.py

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.types import NotFoundError
from app.repositories import UserRepository, WorkoutSessionRepository, WorkoutSetRepository
from app.schemas.base import PageData
from app.schemas.workout_schema import (
    WorkoutSearchParams,
    WorkoutSessionCreate,
    WorkoutSessionRead,
    WorkoutSessionUpdate,
)
from app.services.exercise_service import ExerciseService


class WorkoutService:
    def __init__(
        self,
        db: AsyncSession,
        workout_session_repo: WorkoutSessionRepository,
        workout_set_repo: WorkoutSetRepository,
        exercise_service_repo: ExerciseService,
        user_repo: UserRepository,
    ) -> None:
        self._db = db
        self.workout_session_repo = workout_session_repo
        self.workout_set_repo = workout_set_repo
        self.exercise_service_repo = exercise_service_repo
        self.user_repo = user_repo

    async def create_session(self, user_uuid: str, obj_in: WorkoutSessionCreate) -> WorkoutSessionRead:
        """建立訓練場次與組數（含自動 Fork 機制），整個建立流程為一個原子操作"""
        user = await self.user_repo.get_by_uuid(user_uuid)
        session_data = obj_in.model_dump(exclude={"sets"})
        session_data["user_id"] = user.id
        new_session = await self.workout_session_repo.create(session_data)

        for index, set_in in enumerate(obj_in.sets, 1):
            forked_exercise = await self.exercise_service_repo.fork_exercise(set_in.exercise_id, user_uuid)

            set_data = set_in.model_dump()
            set_data["session_id"] = new_session.id
            set_data["exercise_id"] = forked_exercise.id
            set_data["set_order"] = index

            await self.workout_set_repo.create(set_data)
        workout_session_obj = await self.workout_session_repo.get_session_with_details(new_session.id, user.id)
        if not workout_session_obj:
            raise NotFoundError(message="找不到該健身紀錄")

        return WorkoutSessionRead.model_validate(workout_session_obj)

    async def get_session(self, session_id: int, user_uuid: str) -> WorkoutSessionRead:
        user = await self.user_repo.get_by_uuid(user_uuid)
        session = await self.workout_session_repo.get_session_with_details(session_id, user.id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        return WorkoutSessionRead.model_validate(session)

    async def search_sessions(
        self,
        user_uuid: str,
        params: WorkoutSearchParams,
    ) -> PageData[WorkoutSessionRead]:
        user = await self.user_repo.get_by_uuid(user_uuid)
        page_workout_session_data = await self.workout_session_repo.search_user_sessions(
            user_id=user.id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
            keyword=params.keyword,
        )
        return PageData[WorkoutSessionRead](
            items=[WorkoutSessionRead.model_validate(m) for m in page_workout_session_data.items],
            total=page_workout_session_data.total,
            page=page_workout_session_data.page,
            per_page=page_workout_session_data.per_page,
            total_pages=page_workout_session_data.total_pages,
        )

    async def update_session(self, session_id: int, user_uuid: str, obj_in: WorkoutSessionUpdate) -> WorkoutSessionRead:
        user = await self.user_repo.get_by_uuid(user_uuid)
        session = await self.workout_session_repo.get_session_with_details(session_id, user.id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        update_data = obj_in.model_dump(exclude_unset=True, exclude={"sets"})

        if update_data:
            await self.workout_session_repo.update(session_id, update_data)

        if obj_in.sets is not None:
            # fork_exercise 只做 flush，與後續的 delete + create 共同原子提交
            forked_exercises = []
            for set_in in obj_in.sets:
                forked_exercise = await self.exercise_service_repo.fork_exercise(set_in.exercise_id, user_uuid)
                forked_exercises.append((set_in, forked_exercise))

            await self.workout_set_repo.delete_by_session_id(session_id)

            for index, (set_in, forked_exercise) in enumerate(forked_exercises, start=1):
                set_data = set_in.model_dump()
                set_data["session_id"] = session_id
                set_data["exercise_id"] = forked_exercise.id
                set_data["set_order"] = index
                await self.workout_set_repo.create(set_data)

        return WorkoutSessionRead.model_validate(session)

    async def delete_session(self, session_id: int, user_uuid: str) -> bool:
        user = await self.user_repo.get_by_uuid(user_uuid)
        session = await self.workout_session_repo.get_session_with_details(session_id, user.id)
        if not session:
            raise NotFoundError(message="找不到該訓練紀錄")
        return await self.workout_session_repo.delete(session.id)
