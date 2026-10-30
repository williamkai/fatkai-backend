from app.features.finance.repositories import FinanceSyncStatusRepo
from app.features.fitness.repositories import ExerciseRepository, WorkoutSessionRepository
from app.features.health.repositories import BodyMetricLogRepository
from app.features.nutrition.repositories import DietLogRepository, FoodItemRepository
from app.shared.constants import ModuleCode
from app.use_cases.sync.schemas import SyncStatusItem, SyncStatusResponse, SyncStatusSubItem

type _ModuleRepo = (
    BodyMetricLogRepository
    | FoodItemRepository
    | ExerciseRepository
    | DietLogRepository
    | WorkoutSessionRepository
    | FinanceSyncStatusRepo
)


class GetSyncStatusUseCase:
    """[跨 feature 讀取] 彙總各模組 PWA 增量同步的最新 updated_at，供前端判斷是否需要拉取。"""

    def __init__(  # noqa: PLR0913
        self,
        body_metric_repo: BodyMetricLogRepository,
        food_item_repo: FoodItemRepository,
        exercise_repo: ExerciseRepository,
        diet_log_repo: DietLogRepository,
        workout_session_repo: WorkoutSessionRepository,
        finance_sync_status_repo: FinanceSyncStatusRepo,
    ) -> None:
        self.body_metric_repo = body_metric_repo
        self.food_item_repo = food_item_repo
        self.exercise_repo = exercise_repo
        self.diet_log_repo = diet_log_repo
        self.workout_session_repo = workout_session_repo
        self.finance_sync_status_repo = finance_sync_status_repo

    async def execute(self, user_id: int, active_modules: list[str], is_admin: bool) -> SyncStatusResponse:
        """is_admin 為 True 時（Admin 可繞過模組開通）涵蓋全部支援同步的模組；否則只取 active_modules 內的模組。"""
        active = set(active_modules)
        items: list[SyncStatusItem] = []
        for module, repo in self._module_repos():
            if not is_admin and module.value not in active:
                continue
            if isinstance(repo, FinanceSyncStatusRepo):
                breakdown = await repo.get_latest_updated_at_breakdown(user_id=user_id)
                non_null = [v for v in breakdown.values() if v is not None]
                latest = max(non_null) if non_null else None
                sub_items = [SyncStatusSubItem(key=key, latest_updated_at=value) for key, value in breakdown.items()]
            else:
                latest = await repo.get_latest_updated_at(user_id=user_id)
                sub_items = None
            items.append(SyncStatusItem(module=module, latest_updated_at=latest, sub_items=sub_items))
        return SyncStatusResponse(modules=items)

    def _module_repos(self) -> tuple[tuple[ModuleCode, _ModuleRepo], ...]:
        """支援 PWA 增量同步的模組清單；Note/Files 目前無 /sync 拉取端點，故意不列入。Finance
        底下有多張資料表（見 FinanceSyncStatusRepo），這裡仍是一個 module code 對一個 repo。"""
        return (
            (ModuleCode.BODY_METRIC, self.body_metric_repo),
            (ModuleCode.FOOD_LIB, self.food_item_repo),
            (ModuleCode.EXERCISE_LIB, self.exercise_repo),
            (ModuleCode.DIET_LOG, self.diet_log_repo),
            (ModuleCode.WORKOUT_LOG, self.workout_session_repo),
            (ModuleCode.FINANCE, self.finance_sync_status_repo),
        )
