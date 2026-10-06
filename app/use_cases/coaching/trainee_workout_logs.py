from app.core.exceptions import AccessDeniedError, NotFoundError
from app.features.coaching.models import CoachingRelationship
from app.features.coaching.repositories import CoachingRelationshipRepository
from app.features.fitness.models import WorkoutSession
from app.features.fitness.repositories import WorkoutSessionRepository
from app.features.fitness.schemas.workout_schema import WorkoutSearchParams, WorkoutSessionRead
from app.features.user.repositories import UserRepository
from app.shared.base_schema import PageData
from app.shared.constants import ModuleCode
from app.use_cases.coaching.schemas import TraineeWorkoutSessionRead, TraineeWorkoutSetRead

_RELATIONSHIP_NOT_FOUND = "找不到指導關係"


class TraineeWorkoutLogUseCase:
    """教練讀取學員的 Workout Log（純讀取，不 commit）。

    授權順序（ADR-0011）：路由 guard 已驗教練的 FITNESS_COACHING 與 WORKOUT_LOG →
    請求者是這段「有效」關係的教練 → 學員帳號與 WORKOUT_LOG 仍有效 → 以關係中的學員 owner 查資料。
    學員 id 只從關係取得，絕不接受用戶端傳入。D3：分享全部歷史（含綁定前），title 與 note 皆分享。
    """

    def __init__(
        self,
        relationship_repo: CoachingRelationshipRepository,
        workout_session_repo: WorkoutSessionRepository,
        user_repo: UserRepository,
    ) -> None:
        self.relationship_repo = relationship_repo
        self.workout_session_repo = workout_session_repo
        self.user_repo = user_repo

    async def list_logs(
        self,
        coach_user_id: int,
        relationship_id: int,
        params: WorkoutSearchParams,
    ) -> PageData[TraineeWorkoutSessionRead]:
        relationship = await self._authorize(coach_user_id, relationship_id)
        page_result = await self.workout_session_repo.search_user_sessions(
            user_id=relationship.trainee_user_id,
            page=params.page,
            per_page=params.per_page,
            start_date=params.start_date,
            end_date=params.end_date,
            keyword=params.keyword,
        )
        items = [self._to_trainee_read(item) for item in page_result.items]
        return PageData.from_pagination(page_result, items)

    async def get_log(self, coach_user_id: int, relationship_id: int, session_id: int) -> TraineeWorkoutSessionRead:
        relationship = await self._authorize(coach_user_id, relationship_id)
        session = await self.workout_session_repo.get_session_with_details(session_id, relationship.trainee_user_id)
        if session is None:
            raise NotFoundError(message="找不到訓練紀錄")
        return self._to_trainee_read(session)

    async def _authorize(self, coach_user_id: int, relationship_id: int) -> CoachingRelationship:
        relationship = await self.relationship_repo.get_active_for_coach(relationship_id, coach_user_id)
        if relationship is None:
            raise NotFoundError(message=_RELATIONSHIP_NOT_FOUND)
        eligibility = await self.user_repo.get_module_eligibility(relationship.trainee_user_id, ModuleCode.WORKOUT_LOG)
        if eligibility is None:
            raise NotFoundError(message=_RELATIONSHIP_NOT_FOUND)
        if not eligibility.is_eligible:
            raise AccessDeniedError(message="學員目前無法分享訓練紀錄")
        return relationship

    @staticmethod
    def _to_trainee_read(session: WorkoutSession) -> TraineeWorkoutSessionRead:
        """經由既有 WorkoutSessionRead 取得 total_volume 等計算值，再只挑教練可見的欄位。"""
        full = WorkoutSessionRead.model_validate(session)
        return TraineeWorkoutSessionRead(
            id=full.id,
            title=full.title,
            note=full.note,
            start_time=full.start_time,
            end_time=full.end_time,
            sets=[
                TraineeWorkoutSetRead(
                    set_order=item.set_order,
                    exercise_name=item.exercise_name,
                    exercise_part=item.exercise_part,
                    exercise_image_url=item.exercise_image_url,
                    weight=item.weight,
                    reps=item.reps,
                    rpe=item.rpe,
                    rest_seconds=item.rest_seconds,
                )
                for item in full.sets
            ],
            total_volume=full.total_volume,
            duration_minutes=full.duration_minutes,
        )
