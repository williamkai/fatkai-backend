from datetime import date, timedelta

from app.core.exceptions import BusinessError, NotFoundError
from app.features.coaching.constants import MY_TRAINING_MAX_RELATIONSHIPS
from app.features.coaching.models import CoachingRelationship, TrainingOverride, TrainingProgram
from app.features.coaching.repositories import (
    CoachingRelationshipRepository,
    TrainingOverrideRepository,
    TrainingProgramRepository,
)
from app.features.fitness.repositories import ExerciseRepository
from app.features.user.repositories import PublicUserIdentity, UserRepository
from app.use_cases.coaching._training_views import (
    ExerciseInfo,
    ResolvedDay,
    load_exercise_info,
    resolve_day,
    row_exercise_ids,
    to_content_read,
    to_set_read,
)
from app.use_cases.coaching._views import to_counterpart
from app.use_cases.coaching.schemas import (
    DraftSetRead,
    MyTrainingDayRead,
    MyTrainingEntryRead,
    MyTrainingRead,
    WorkoutDraftRead,
)
from app.utils.date_utils import today_tpe

_DAYS_PER_WEEK = 7


class _TrainingContext:
    """一次查詢批次載入的資料：有效關係、各關係的計畫與指定日期的特別安排。"""

    def __init__(
        self,
        relationships: list[CoachingRelationship],
        programs: dict[int, TrainingProgram],
        overrides: dict[tuple[int, date], TrainingOverride],
    ) -> None:
        self.relationships = relationships
        self.programs = programs
        self.overrides = overrides


class _TrainingContextLoader:
    """學員端課表解析共用的批次載入（2 次課表查詢，不逐關係或逐日查）。"""

    def __init__(
        self,
        relationship_repo: CoachingRelationshipRepository,
        program_repo: TrainingProgramRepository,
        override_repo: TrainingOverrideRepository,
    ) -> None:
        self.relationship_repo = relationship_repo
        self.program_repo = program_repo
        self.override_repo = override_repo

    async def load(self, trainee_user_id: int, dates: list[date]) -> _TrainingContext:
        relationships = await self.relationship_repo.list_active_as_trainee(
            trainee_user_id, limit=MY_TRAINING_MAX_RELATIONSHIPS
        )
        relationship_ids = [item.id for item in relationships]
        programs = await self.program_repo.list_active_by_relationship_ids(relationship_ids)
        overrides = await self.override_repo.list_active_by_relationships_and_dates(relationship_ids, dates)
        return _TrainingContext(
            relationships,
            {item.relationship_id: item for item in programs},
            {(item.relationship_id, item.override_date): item for item in overrides},
        )


class GetMyTrainingUseCase:
    """學員查某天或某週的訓練：有特別安排整天取代，否則取週期計畫對應星期（D4c）。

    只需登入與 WORKOUT_LOG，不查教練資格（ADR-0011）；只看有效關係，解除後立即失效（D4d）。
    每位有效關係的教練分別列出，無寫入副作用。
    """

    def __init__(  # noqa: PLR0913
        self,
        relationship_repo: CoachingRelationshipRepository,
        program_repo: TrainingProgramRepository,
        override_repo: TrainingOverrideRepository,
        exercise_repo: ExerciseRepository,
        user_repo: UserRepository,
    ) -> None:
        self.loader = _TrainingContextLoader(relationship_repo, program_repo, override_repo)
        self.exercise_repo = exercise_repo
        self.user_repo = user_repo

    async def execute(
        self,
        trainee_user_id: int,
        target_date: date | None,
        week_of: date | None,
    ) -> MyTrainingRead:
        if target_date is not None and week_of is not None:
            raise BusinessError(message="date 與 week_of 只能擇一提供")
        dates = self._resolve_dates(target_date, week_of)
        context = await self.loader.load(trainee_user_id, dates)
        resolved = {
            (item.id, day): resolve_day(item.id, day, context.overrides, context.programs)
            for item in context.relationships
            for day in dates
        }
        infos = await load_exercise_info(
            self.exercise_repo,
            {exercise_id for day in resolved.values() for exercise_id in row_exercise_ids(day.rows)},
        )
        identities = await self.user_repo.map_public_identity_by_user_ids(
            [item.coach_user_id for item in context.relationships]
        )
        days = [
            MyTrainingDayRead(
                training_date=day,
                weekday=day.isoweekday(),
                entries=[
                    self._to_entry(item, resolved[(item.id, day)], identities[item.coach_user_id], infos)
                    for item in context.relationships
                ],
            )
            for day in dates
        ]
        return MyTrainingRead(start_date=dates[0], end_date=dates[-1], days=days)

    @staticmethod
    def _resolve_dates(target_date: date | None, week_of: date | None) -> list[date]:
        if week_of is None:
            return [target_date or today_tpe()]
        monday = week_of - timedelta(days=week_of.weekday())
        return [monday + timedelta(days=offset) for offset in range(_DAYS_PER_WEEK)]

    @staticmethod
    def _to_entry(
        relationship: CoachingRelationship,
        day: ResolvedDay,
        coach_identity: PublicUserIdentity,
        infos: dict[int, ExerciseInfo],
    ) -> MyTrainingEntryRead:
        content = to_content_read(day.title, day.note, day.rows, infos)
        return MyTrainingEntryRead(
            title=content.title,
            note=content.note,
            sets=content.sets,
            relationship_id=relationship.id,
            coach=to_counterpart(coach_identity),
            source=day.source,
            override_id=day.override_id,
            program_id=day.program_id,
        )


class GetWorkoutDraftUseCase:
    """學員取得可帶入訓練編輯器的預填內容（純 GET，不建立 Fork 或紀錄）。

    預設依日期解析（特別安排優先）；帶 program_weekday 則直接取週期計畫的那個星期。
    已被刪除的動作不放進預填，另列名稱讓學員重新選擇。保存時走既有 POST /workout-logs（Fork 規則照舊）。
    """

    def __init__(
        self,
        relationship_repo: CoachingRelationshipRepository,
        program_repo: TrainingProgramRepository,
        override_repo: TrainingOverrideRepository,
        exercise_repo: ExerciseRepository,
    ) -> None:
        self.loader = _TrainingContextLoader(relationship_repo, program_repo, override_repo)
        self.relationship_repo = relationship_repo
        self.exercise_repo = exercise_repo

    async def execute(
        self,
        trainee_user_id: int,
        relationship_id: int,
        target_date: date | None,
        program_weekday: int | None,
    ) -> WorkoutDraftRead:
        draft_date = target_date or today_tpe()
        context = await self.loader.load(trainee_user_id, [draft_date])
        relationship = next((item for item in context.relationships if item.id == relationship_id), None)
        if relationship is None:
            raise NotFoundError(message="找不到指導關係")
        resolved = self._resolve(relationship_id, draft_date, program_weekday, context)
        infos = await load_exercise_info(self.exercise_repo, row_exercise_ids(resolved.rows))
        sets = [to_set_read(row, infos) for row in resolved.rows]
        usable = [item for item in sets if item.exercise_available]
        unavailable = sorted(
            {item.exercise_name or f"動作 {item.exercise_id}" for item in sets if not item.exercise_available}
        )
        return WorkoutDraftRead(
            relationship_id=relationship_id,
            training_date=draft_date,
            source=resolved.source,
            title=resolved.title,
            note=resolved.note,
            sets=[
                DraftSetRead(
                    exercise_id=item.exercise_id,
                    exercise_name=item.exercise_name,
                    exercise_part=item.exercise_part,
                    exercise_image_url=item.exercise_image_url,
                    reps=item.reps,
                    weight=item.weight,
                    rpe=item.rpe,
                    rest_seconds=item.rest_seconds,
                    note=item.note,
                )
                for item in usable
            ],
            unavailable_exercises=unavailable,
        )

    @staticmethod
    def _resolve(
        relationship_id: int,
        draft_date: date,
        program_weekday: int | None,
        context: _TrainingContext,
    ) -> ResolvedDay:
        if program_weekday is None:
            return resolve_day(relationship_id, draft_date, context.overrides, context.programs)
        # 指定週期計畫的某個星期：忽略該日的特別安排，只取計畫格子
        anchor = draft_date - timedelta(days=draft_date.weekday()) + timedelta(days=program_weekday - 1)
        return resolve_day(relationship_id, anchor, {}, context.programs)
