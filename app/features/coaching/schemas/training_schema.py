from datetime import date, datetime
from typing import Self

from pydantic import Field, model_validator

from app.features.coaching.constants import (
    TRAINING_INTEGER_MAX,
    TRAINING_NOTE_MAX_LENGTH,
    TRAINING_TITLE_MAX_LENGTH,
    WEEKDAY_MAX,
    WEEKDAY_MIN,
)
from app.features.coaching.schemas._types import TargetRpeApiDecimal, TargetWeightApiDecimal
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import WORKOUT_SETS_MAX_PER_SESSION

_TITLE_FIELD = Field(default=None, max_length=TRAINING_TITLE_MAX_LENGTH, description="標題")
_NOTE_FIELD = Field(default=None, max_length=TRAINING_NOTE_MAX_LENGTH, description="備註（最多 200 字）")


class TrainingSetInput(AutoSchema):
    """一組的「目標」（不是實際成果）；欄位對齊 WorkoutSet，次數必填，其餘選填。"""

    exercise_id: int = Field(ge=1, le=TRAINING_INTEGER_MAX, description="動作 ID，只能是 Public Exercise")
    reps: int = Field(gt=0, le=TRAINING_INTEGER_MAX, description="目標次數")
    weight: TargetWeightApiDecimal | None = Field(default=None, description="目標重量 (kg)")
    rpe: TargetRpeApiDecimal | None = Field(default=None, description="目標 RPE (1-10)")
    rest_seconds: int | None = Field(default=None, ge=0, le=TRAINING_INTEGER_MAX, description="目標組間休息秒數")
    note: str | None = Field(default=None, max_length=TRAINING_NOTE_MAX_LENGTH, description="這一組的備註")


class TrainingContentInput(AutoSchema):
    """課表內容：標題、備註與依序排列的組數目標。沒有標題、備註也沒有組數代表休息。"""

    title: str | None = _TITLE_FIELD
    note: str | None = _NOTE_FIELD
    sets: list[TrainingSetInput] = Field(
        default_factory=list,
        max_length=WORKOUT_SETS_MAX_PER_SESSION,
        description=f"依序的組數目標（最多 {WORKOUT_SETS_MAX_PER_SESSION} 組，與單次訓練上限一致）",
    )

    @property
    def is_empty(self) -> bool:
        return not (self.title or self.note or self.sets)


# ── 模板 ───────────────────────────────────────────────────────────────────


class TemplateCreate(TrainingContentInput):
    """建立模板：內容欄位即模板內容。"""


class TemplateUpdate(AutoSchema):
    """修改模板；有帶的欄位才修改，sets 帶了就全量替換。必須帶 expected_version，不符回 409。"""

    expected_version: int = Field(ge=1, description="呼叫端看到的模板內容版本")
    title: str | None = _TITLE_FIELD
    note: str | None = _NOTE_FIELD
    sets: list[TrainingSetInput] | None = Field(
        default=None,
        max_length=WORKOUT_SETS_MAX_PER_SESSION,
        description="若提供則全量替換組數",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def reject_sets_null(self) -> Self:
        if "sets" in self.model_fields_set and self.sets is None:
            raise ValueError("sets 不可設為 null")
        # 只帶 expected_version 的空 PATCH 不改任何內容，卻會遞增 version 使他人持有的版本失效，比照 OverrideUpdate 拒絕
        if not self.model_fields_set & {"title", "note", "sets"}:
            raise ValueError("至少要提供 title、note 或 sets")
        return self


class TemplateListParams(AutoSchema):
    keyword: str | None = Field(default=None, max_length=100, description="模糊搜尋標題")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁筆數 (最大 100)")


class TemplateSummaryRead(AutoSchema):
    id: int
    title: str | None
    note: str | None
    version: int
    set_count: int
    created_at: datetime
    updated_at: datetime


# ── 週期計畫 ───────────────────────────────────────────────────────────────


class ProgramDayInput(AutoSchema):
    """計畫的某一天：直接帶內容，或 from_template_id 從模板庫複製快照，兩者擇一。"""

    weekday: int = Field(ge=WEEKDAY_MIN, le=WEEKDAY_MAX, description="ISO 星期：週一=1…週日=7")
    content: TrainingContentInput | None = Field(default=None, description="直接帶入的內容；空內容代表休息")
    from_template_id: int | None = Field(default=None, ge=1, description="從自己的模板庫複製（快照）")

    @model_validator(mode="after")
    def exactly_one_source(self) -> Self:
        if (self.content is None) == (self.from_template_id is None):
            raise ValueError("content 與 from_template_id 必須擇一提供")
        return self


class ProgramReplace(AutoSchema):
    """建立或取代整份週期計畫；未列出的星期代表休息。"""

    days: list[ProgramDayInput] = Field(max_length=WEEKDAY_MAX, description="有內容的星期，每個星期最多一格")

    @model_validator(mode="after")
    def unique_weekdays(self) -> Self:
        weekdays = [day.weekday for day in self.days]
        if len(weekdays) != len(set(weekdays)):
            raise ValueError("同一個星期只能出現一次")
        return self


class ProgramPatch(ProgramReplace):
    """逐格調整：只替換列出的星期；空內容代表把那天改為休息。必須帶 expected_version，不符回 409。"""

    expected_version: int = Field(ge=1, description="呼叫端看到的計畫內容版本")

    @model_validator(mode="after")
    def require_days(self) -> Self:
        # days 為空的 PATCH 不改任何星期，卻會遞增 version；整份清空請改用 PUT／DELETE
        if not self.days:
            raise ValueError("至少要提供一個星期的調整")
        return self


# ── 特別安排 ───────────────────────────────────────────────────────────────


class OverrideCreate(AutoSchema):
    """建立特別安排：日期須為今天以後；內容三擇一（直接帶、模板、計畫某星期）。內容的 note 即說明備註。"""

    override_date: date = Field(description="臺北曆日，須為今天以後")
    content: TrainingContentInput | None = None
    from_template_id: int | None = Field(default=None, ge=1)
    from_program_weekday: int | None = Field(
        default=None, ge=WEEKDAY_MIN, le=WEEKDAY_MAX, description="複製目前週期計畫的某個星期"
    )

    @model_validator(mode="after")
    def exactly_one_source(self) -> Self:
        provided = [self.content is not None, self.from_template_id is not None, self.from_program_weekday is not None]
        if sum(provided) != 1:
            raise ValueError("content、from_template_id、from_program_weekday 必須擇一提供")
        return self


class OverrideUpdate(AutoSchema):
    """修改特別安排：改日期（須今天以後）與／或整份取代內容。"""

    override_date: date | None = Field(default=None, json_schema_extra=omit_null_in_json_schema)
    content: TrainingContentInput | None = Field(default=None, json_schema_extra=omit_null_in_json_schema)

    @model_validator(mode="after")
    def validate_fields(self) -> Self:
        for name in ("override_date", "content"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} 不可設為 null")
        if not self.model_fields_set:
            raise ValueError("至少要提供 override_date 或 content")
        return self


class OverrideListParams(AutoSchema):
    from_date: date | None = Field(default=None, description="只列出這個日期（含）之後的特別安排")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁筆數 (最大 100)")


class OverrideSummaryRead(AutoSchema):
    id: int
    relationship_id: int
    override_date: date
    title: str | None
    note: str | None
    set_count: int
    created_at: datetime
    updated_at: datetime
