from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from app.features.fitness.constants import (
    FITNESS_INTEGER_MAX,
    WORKOUT_DASHBOARD_FILTER_MAX_ITEMS,
    WORKOUT_NOTE_MAX_LENGTH,
)
from app.features.fitness.schemas._decimal_types import (
    WorkoutRpeApiDecimal,
    WorkoutRpeInputApiDecimal,
    WorkoutWeightApiDecimal,
)
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import WORKOUT_SETS_MAX_PER_SESSION
from app.shared.date_range import validate_date_range_order
from app.shared.numeric import ApiDecimal, decimal_round, to_decimal
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor

FitnessRecordId = Annotated[int, Field(ge=1, le=FITNESS_INTEGER_MAX)]
WorkoutSessionTitleFilter = Annotated[str, Field(max_length=100)]
WorkoutExercisePartFilter = Annotated[str, Field(max_length=50)]


class WorkoutSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 訓練紀錄列表篩選
    """

    keyword: str | None = Field(
        default=None, max_length=200, description="模糊搜尋標題 (title) 或心得 (note)（最多 200 字元）"
    )
    start_date: date | None = Field(default=None, description="起始日期 (YYYY-MM-DD)")
    end_date: date | None = Field(default=None, description="結束日期 (YYYY-MM-DD)")
    page: int = Field(default=1, ge=1, description="當前頁碼")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數")

    @model_validator(mode="after")
    def validate_date_range(self) -> WorkoutSearchParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class WorkoutSyncParams(AutoSchema):
    """[搜尋參數封裝] PWA 離線本地鏡像的增量同步查詢"""

    since: AwareDatetime | None = Field(
        default=None,
        title="同步游標",
        description="只回傳 updated_at 晚於此時間的紀錄（含已刪除）；未填代表裝置尚無本地鏡像，回傳全部歷史",
    )
    page: int = Field(default=1, ge=1, title="頁碼")
    after_id: SyncAfterId
    per_page: int = Field(default=100, ge=1, le=200, title="每頁筆數")

    @model_validator(mode="after")
    def validate_cursor(self) -> Self:
        validate_sync_cursor(self.since, self.after_id)
        return self


class WorkoutFilterMetadataParams(AutoSchema):
    """
    [搜尋參數封裝] 訓練圖表過濾器選項篩選
    """

    start_date: date = Field(..., description="起始日期 (YYYY-MM-DD)")
    end_date: date = Field(..., description="結束日期 (YYYY-MM-DD)")

    @model_validator(mode="after")
    def validate_date_range(self) -> WorkoutFilterMetadataParams:
        validate_date_range_order(self.start_date, self.end_date)
        return self


class WorkoutSetBase(AutoSchema):
    """
    [基礎模型] 訓練組數共用欄位
    """

    weight: WorkoutWeightApiDecimal = Field(default=Decimal("0.00"), description="重量 (kg)", examples=[50.50])
    reps: int = Field(..., gt=0, le=FITNESS_INTEGER_MAX, description="次數 (必須大於 0)", examples=[10])
    rpe: WorkoutRpeApiDecimal | None = Field(
        None, description="自覺強度 (RPE)；寫入限 1–10，早期資料可能為 0", examples=[8.0]
    )
    rest_seconds: int | None = Field(
        None,
        ge=0,
        le=FITNESS_INTEGER_MAX,
        description="休息秒數",
        examples=[90],
    )


class WorkoutSetCreate(WorkoutSetBase):
    """
    [建立請求] 單一訓練組數
    通常不單獨使用，而是夾在 WorkoutSessionCreate 中作為列表傳入
    """

    exercise_id: FitnessRecordId = Field(..., description="動作 ID (可以是公開庫或私有庫的 ID)")
    rpe: WorkoutRpeInputApiDecimal | None = Field(None, description="自覺強度 (RPE 1-10)", examples=[8.0])
    client_uuid: ClientUuid = Field(default_factory=uuid4)


def _reject_duplicate_set_client_uuids(sets: list[WorkoutSetCreate] | None) -> None:
    """同一請求內的 sets 不可重複 client_uuid（全表唯一，重複必撞鍵）。"""
    if sets is None:
        return
    uuids = [set_in.client_uuid for set_in in sets]
    if len(set(uuids)) != len(uuids):
        raise ValueError("sets 內的 client_uuid 不可重複")


class WorkoutSessionCreate(AutoSchema):
    """
    [建立請求] 訓練場次 (Aggregate Root)
    支援「一次性寫入」：同時建立場次與底下的多筆組數
    """

    title: str | None = Field(None, max_length=100, description="訓練標題", examples=["胸背超級組日"])
    note: str | None = Field(
        None,
        max_length=WORKOUT_NOTE_MAX_LENGTH,
        description=f"訓練心得／筆記，最多 {WORKOUT_NOTE_MAX_LENGTH} 字元",
    )
    start_time: AwareDatetime = Field(..., description="開始時間，須含時區")
    end_time: AwareDatetime | None = Field(None, description="結束時間，須含時區")
    sets: list[WorkoutSetCreate] = Field(
        default=[],
        max_length=WORKOUT_SETS_MAX_PER_SESSION,
        description=f"本次訓練的所有組數明細（最多 {WORKOUT_SETS_MAX_PER_SESSION} 組）",
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @model_validator(mode="after")
    def validate_time_range(self) -> WorkoutSessionCreate:
        if self.end_time is not None and self.end_time < self.start_time:
            raise ValueError("end_time 不可早於 start_time")
        return self

    @model_validator(mode="after")
    def validate_unique_set_uuids(self) -> WorkoutSessionCreate:
        _reject_duplicate_set_client_uuids(self.sets)
        return self


class WorkoutSessionUpdate(AutoSchema):
    """
    [更新請求] 修改訓練場次
    注意：對於 sets 的更新通常較為複雜 (新增/刪除/修改)，
    這裡採用「全量替換」或「差異更新」策略，視後端 Service 實作而定。
    """

    title: str | None = Field(None, max_length=100, description="訓練標題")
    note: str | None = Field(
        None,
        max_length=WORKOUT_NOTE_MAX_LENGTH,
        description=f"訓練心得／筆記，最多 {WORKOUT_NOTE_MAX_LENGTH} 字元",
    )
    start_time: AwareDatetime | None = Field(
        None, description="開始時間，須含時區", json_schema_extra=omit_null_in_json_schema
    )
    end_time: AwareDatetime | None = Field(None, description="結束時間，須含時區")
    sets: list[WorkoutSetCreate] | None = Field(
        None,
        max_length=WORKOUT_SETS_MAX_PER_SESSION,
        description=(f"若提供此陣列，將會刪除舊有組數並完全覆蓋（最多 {WORKOUT_SETS_MAX_PER_SESSION} 組；請謹慎使用）"),
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> WorkoutSessionUpdate:
        if "start_time" in self.model_fields_set and self.start_time is None:
            raise ValueError("start_time 不可設為 null")
        return self

    @model_validator(mode="after")
    def validate_unique_set_uuids(self) -> WorkoutSessionUpdate:
        _reject_duplicate_set_client_uuids(self.sets)
        return self


class WorkoutSetRead(WorkoutSetBase):
    """
    [回傳格式] 訓練組數詳情
    包含扁平化的動作名稱，方便前端直接顯示，不用再拿 ID 去查表
    """

    id: int = Field(..., description="組數 ID")
    session_id: int = Field(..., description="所屬場次 ID")
    set_order: int = Field(..., description="由陣列順序決定的組數排序")
    exercise_id: int = Field(..., description="動作 ID")
    exercise_name: str | None = Field(None, description="動作名稱")
    exercise_part: str | None = Field(None, description="訓練部位")
    exercise_image_url: str | None = Field(None, description="動作代表圖片網址")


class WorkoutSessionRead(AutoSchema):
    """
    [回傳格式] 完整訓練場次 (Aggregate Root)
    """

    id: int = Field(..., description="場次 ID")
    user_id: int = Field(..., description="建立者 ID")
    title: str | None = Field(None, description="訓練標題")
    note: str | None = Field(None, description="訓練心得")
    start_time: datetime = Field(..., description="開始時間")
    end_time: datetime | None = Field(None, description="結束時間")
    sets: list[WorkoutSetRead] = Field(default_factory=list, description="訓練組數清單 (已包含動作名稱等詳細資訊)")
    client_uuid: ClientUuid
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_volume(self) -> ApiDecimal:
        """總訓練量 (kg × reps)，由已載入的組數即時計算"""
        total = sum((s.weight * s.reps for s in self.sets), Decimal("0"))
        return decimal_round(total, 2)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def duration_minutes(self) -> int | None:
        """訓練時長（分鐘），end_time 未設定時回傳 None"""
        if self.end_time is None:
            return None
        return int((self.end_time - self.start_time).total_seconds() / 60)


class WorkoutSessionSyncRead(WorkoutSessionRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )


# 算是新功能嗎？ 這邊以下是健身圖表前參數設定


class ExerciseOption(AutoSchema):
    """
    [選項封裝] 健身動作簡易資訊
    """

    id: int = Field(..., description="動作 ID")
    name: str = Field(..., description="動作名稱")
    part: str | None = Field(default=None, description="訓練部位")
    exercise_type: str | None = Field(default=None, description="動作類型 (槓鈴/啞鈴/機械...)")


class WorkoutFilterMetadataResponse(AutoSchema):
    """
    [回應封裝] 訓練紀錄過濾器元數據清單
    """

    session_titles: list[str] = Field(default_factory=list, description="該期間內出現過的訓練標題清單 (如: 週一推胸日)")
    exercise_parts: list[str] = Field(default_factory=list, description="該期間內涵蓋的訓練部位清單 (如: 胸部、腿部)")
    exercises: list[ExerciseOption] = Field(
        default_factory=list, description="該期間內實際執行過的動作清單 (包含 ID 與名稱)"
    )


class WorkoutAggregationParams(AutoSchema):
    """[搜尋參數封裝] 訓練儀表板過濾條件"""

    start_date: date = Field(..., description="起始日期 (YYYY-MM-DD)")
    end_date: date = Field(..., description="結束日期 (YYYY-MM-DD)")
    session_titles: list[WorkoutSessionTitleFilter] | None = Field(
        default=None,
        max_length=WORKOUT_DASHBOARD_FILTER_MAX_ITEMS,
        description=f"依標題過濾（去重後最多 {WORKOUT_DASHBOARD_FILTER_MAX_ITEMS} 項）",
    )
    exercise_parts: list[WorkoutExercisePartFilter] | None = Field(
        default=None,
        max_length=WORKOUT_DASHBOARD_FILTER_MAX_ITEMS,
        description=f"依部位過濾（去重後最多 {WORKOUT_DASHBOARD_FILTER_MAX_ITEMS} 項）",
    )
    exercise_ids: list[FitnessRecordId] | None = Field(
        default=None,
        max_length=WORKOUT_DASHBOARD_FILTER_MAX_ITEMS,
        description=f"依特定動作ID過濾（去重後最多 {WORKOUT_DASHBOARD_FILTER_MAX_ITEMS} 項）",
    )
    min_weight_thresholds: dict[FitnessRecordId, WorkoutWeightApiDecimal] | None = Field(
        default=None,
        max_length=WORKOUT_DASHBOARD_FILTER_MAX_ITEMS,
        description=(
            f"自訂各動作的最小重量閾值（最多 {WORKOUT_DASHBOARD_FILTER_MAX_ITEMS} 項）。"
            "格式: {exercise_id: min_weight}"
        ),
    )

    @field_validator("session_titles", "exercise_parts", "exercise_ids", mode="before")
    @classmethod
    def deduplicate_raw_filter_lists(cls, values: object) -> object:
        if not isinstance(values, list):
            return values
        deduplicated: list[object] = []
        seen: set[tuple[type, str | int | float | bool]] = set()
        for value in values:
            if not isinstance(value, (str, int, float, bool)):
                deduplicated.append(value)
                continue
            key = (type(value), value)
            if key not in seen:
                seen.add(key)
                deduplicated.append(value)
        return deduplicated

    @model_validator(mode="after")
    def validate_date_range(self) -> WorkoutAggregationParams:
        validate_date_range_order(self.start_date, self.end_date)
        if self.session_titles is not None:
            self.session_titles = list(dict.fromkeys(self.session_titles))
        if self.exercise_parts is not None:
            self.exercise_parts = list(dict.fromkeys(self.exercise_parts))
        if self.exercise_ids is not None:
            self.exercise_ids = list(dict.fromkeys(self.exercise_ids))
        return self


class WorkoutSetDetail(AutoSchema):
    """[第 4 層] 單組訓練明細"""

    set_id: int = Field(..., description="訓練組 ID")
    session_id: int = Field(..., description="所屬訓練場次 ID")
    session_start_time: datetime = Field(..., description="所屬訓練場次開始時間")
    set_order: int = Field(
        ...,
        description="該場次內的組數順序，不代表整個單日紀錄的連續順序",
    )
    weight: ApiDecimal = Field(..., description="重量 (kg)")
    reps: int = Field(..., description="次數")
    rpe: ApiDecimal | None = Field(None, description="自覺強度 (RPE)")

    @computed_field
    def display_text(self) -> str:
        rounded_weight = decimal_round(to_decimal(self.weight), 2)
        weight_str = format(rounded_weight, "f").rstrip("0").rstrip(".")
        rpe_str = f" @RPE {self.rpe}" if self.rpe is not None else ""
        return f"{weight_str}kg x {self.reps}{rpe_str}"


class DailyExerciseRecord(AutoSchema):
    """[第 3 層] 單日單一動作的聚合紀錄"""

    record_date: date = Field(..., description="紀錄日期")
    max_weight: ApiDecimal = Field(..., description="當日最高重量（保留 2 位小數）")
    total_volume: ApiDecimal = Field(..., description="當日總容量 (kg，保留 2 位小數)")
    avg_weight: ApiDecimal = Field(..., description="當日平均重量 (kg，保留 2 位小數)")
    total_sets: int = Field(..., description="當日有效組數")
    sets: list[WorkoutSetDetail] = Field(..., description="當日各組明細")


class ExerciseProgressSummary(AutoSchema):
    """[第 2 層] 單一動作的歷史進展"""

    exercise_id: int = Field(..., description="動作 ID")
    exercise_name: str = Field(..., description="動作名稱")
    daily_records: list[DailyExerciseRecord] = Field(..., description="按日期排序的紀錄列表")


class PartProgressSummary(AutoSchema):
    """[第 1 層] 訓練部位分群"""

    part_name: str | None = Field(..., description="部位名稱 (若無則為 null 或 '其他')")
    exercises: list[ExerciseProgressSummary] = Field(..., description="該部位包含的動作進展")


class WorkoutDashboardResponse(AutoSchema):
    """[回傳格式] 訓練儀表板整合數據"""

    start_date: date = Field(..., description="查詢起始日期")
    end_date: date = Field(..., description="查詢結束日期")

    # 核心數據：部位 -> 動作 -> 日期 -> 組數 的完美巢狀結構
    parts_progress: list[PartProgressSummary] = Field(
        default_factory=list, description="按部位與動作分群的成長曲線數據"
    )
