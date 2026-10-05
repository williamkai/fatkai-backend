from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.features.coaching.constants import RelationshipRole
from app.shared.base_schema import AutoSchema
from app.shared.numeric import ApiDecimal


class CounterpartRead(AutoSchema):
    """關係或邀請中的對方最少公開身分。"""

    user_uuid: UUID
    nickname: str | None


class InvitationPreviewRead(AutoSchema):
    """預覽邀請：不消耗邀請，只讓學員決定是否同意。"""

    coach: CounterpartRead
    expires_at: datetime
    consent_version: int
    consent_items: list[str]


class RelationshipSummaryRead(AutoSchema):
    id: int
    my_role: RelationshipRole
    counterpart: CounterpartRead
    consent_version: int
    created_at: datetime
    ended_at: datetime | None
    is_active: bool


class RelationshipDetailRead(RelationshipSummaryRead):
    """單一關係：附同意內容；不附任何 Workout Log。"""

    consent_items: list[str]


class TraineeWorkoutSetRead(AutoSchema):
    """教練可見的組數欄位；不含組數／動作 id（動作是學員自己的 Fork，教練無法引用）。"""

    set_order: int
    exercise_name: str | None
    exercise_part: str | None
    exercise_image_url: str | None
    weight: ApiDecimal
    reps: int
    rpe: ApiDecimal | None
    rest_seconds: int | None


class TraineeWorkoutSessionRead(AutoSchema):
    """教練讀取學員的 Workout Log 專用 DTO（D3：含 title 與 note）。

    刻意不含 user_id、client_uuid、updated_at 與刪除狀態，不回傳學員完整本人 DTO 後再假定前端會隱藏。
    """

    id: int
    title: str | None
    note: str | None
    start_time: datetime
    end_time: datetime | None
    sets: list[TraineeWorkoutSetRead] = Field(default_factory=list)
    total_volume: ApiDecimal
    duration_minutes: int | None


# ── 課表（模板、週期計畫、特別安排）與學員端 ─────────────────────────────────────

TrainingSource = Literal["override", "program", "none"]


class TrainingSetRead(AutoSchema):
    """一組目標，附動作顯示資料；動作已被刪除時 exercise_available=false，匯入時會被略過。"""

    set_order: int
    exercise_id: int
    exercise_name: str | None
    exercise_part: str | None
    exercise_image_url: str | None
    exercise_available: bool
    reps: int
    weight: ApiDecimal | None
    rpe: ApiDecimal | None
    rest_seconds: int | None
    note: str | None


class TrainingContentRead(AutoSchema):
    title: str | None
    note: str | None
    sets: list[TrainingSetRead]


class TemplateRead(TrainingContentRead):
    id: int
    version: int
    created_at: datetime
    updated_at: datetime


class ProgramDayRead(TrainingContentRead):
    weekday: int


class ProgramRead(AutoSchema):
    """週期計畫；days 只列有內容的星期，沒列出的星期是休息。"""

    id: int
    relationship_id: int
    version: int
    days: list[ProgramDayRead]
    created_at: datetime
    updated_at: datetime


class OverrideRead(TrainingContentRead):
    id: int
    relationship_id: int
    override_date: date
    created_at: datetime
    updated_at: datetime


class MyTrainingEntryRead(TrainingContentRead):
    """學員在某天、某位教練下的訓練。source=override 表示「教練特別安排」（note 為說明）；
    source=program 且內容為空代表休息；source=none 代表這位教練沒有任何安排。"""

    relationship_id: int
    coach: CounterpartRead
    source: TrainingSource
    override_id: int | None
    program_id: int | None


class MyTrainingDayRead(AutoSchema):
    training_date: date
    weekday: int
    entries: list[MyTrainingEntryRead]


class MyTrainingRead(AutoSchema):
    start_date: date
    end_date: date
    days: list[MyTrainingDayRead]


class DraftSetRead(AutoSchema):
    """可帶入訓練編輯器的預填組；目標不是實際成果，exercise_id 為 Public Exercise（儲存時由既有 Fork 規則處理）。"""

    exercise_id: int
    exercise_name: str | None
    exercise_part: str | None
    exercise_image_url: str | None
    reps: int
    weight: ApiDecimal | None
    rpe: ApiDecimal | None
    rest_seconds: int | None
    note: str | None


class WorkoutDraftRead(AutoSchema):
    relationship_id: int
    training_date: date
    source: TrainingSource
    title: str | None
    note: str | None
    sets: list[DraftSetRead]
    unavailable_exercises: list[str] = Field(description="已被刪除而略過的動作名稱，需由學員重新選擇")
