import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, field_validator, model_validator

from app.features.user.schemas.user_preferences_schema import UserPreferencesField, UserPreferencesPatch
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import BodyGoalType, Gender, ModuleAccessStatus, RoleName
from app.shared.numeric import ApiDecimal, normalize_decimal_places
from app.shared.types import BcryptPassword, NormalizedEmail, PublicUserUuid, TurnstileToken
from app.utils.date_utils import today_tpe

# 三個營養素比例的跨欄位規則由 model validator 檢查；寫進欄位說明讓 OpenAPI 呼叫端事先得知（L-013）
_MACRO_RATIO_DESC = "{label}；carbs_ratio、protein_ratio、fat_ratio 須三個一起送出且總和為 100，不可只更新其中一個"
_TARGET_WEIGHT_MAX = Decimal("9999.99")
_TARGET_WEIGHT_MAX_DIGITS = 6
_TARGET_WEIGHT_PLACES = 2


def _normalize_target_weight(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("目標體重超出可儲存範圍")
    return normalize_decimal_places(value, _TARGET_WEIGHT_PLACES)


TargetWeightApiDecimal = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_target_weight),
    Field(
        ge=-_TARGET_WEIGHT_MAX,
        le=_TARGET_WEIGHT_MAX,
        max_digits=_TARGET_WEIGHT_MAX_DIGITS,
        decimal_places=_TARGET_WEIGHT_PLACES,
    ),
]


class UserCreate(AutoSchema):
    username: str = Field(
        ..., min_length=3, max_length=50, description="使用者帳號 (必須唯一，建議使用英數組合)", examples=["fatkai"]
    )
    email: NormalizedEmail = Field(..., max_length=100, description="電子信箱", examples=["kai@example.com"])
    password: BcryptPassword = Field(
        ...,
        min_length=8,
        description="登入密碼（至少8碼，需含大小寫字母與數字，UTF-8編碼最多72 bytes）",
        examples=["Secret123"],
    )
    turnstile_token: TurnstileToken = Field(
        ...,
        min_length=1,
        description="Cloudflare Turnstile 一次性 token",
        examples=["0.xxx"],
    )

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Z]", v):
            raise ValueError("密碼必須包含至少一個大寫字母")
        if not re.search(r"[a-z]", v):
            raise ValueError("密碼必須包含至少一個小寫字母")
        if not re.search(r"\d", v):
            raise ValueError("密碼必須包含至少一個數字")
        return v


class UserProfileUpdate(AutoSchema):
    nickname: str | None = Field(None, max_length=50, description="顯示暱稱", examples=["凱哥"])
    purpose: str | None = Field(None, max_length=500, description="使用目的/自我介紹", examples=["為了備戰健美比賽"])
    gender: Gender | None = Field(
        None,
        description=f"性別 ({', '.join([gender.value for gender in Gender])}",
        examples=[Gender.MALE.value, Gender.FEMALE.value, Gender.OTHER.value],
    )
    birthday: date | None = Field(
        None,
        description="生日 (用於計算年齡與代謝率，不可晚於台北曆日今日)",
        examples=["1995-05-20"],
    )
    avatar_url: str | None = Field(
        None,
        max_length=2048,
        description="大頭貼連結 (通常由上傳 API 回傳 URL 後填入)",
        examples=["https://cdn.example.com/avatar/123.jpg"],
    )
    carbs_ratio: int | None = Field(
        None,
        ge=0,
        le=100,
        description=_MACRO_RATIO_DESC.format(label="碳水比例(%)"),
        examples=[50],
        json_schema_extra=omit_null_in_json_schema,
    )
    protein_ratio: int | None = Field(
        None,
        ge=0,
        le=100,
        description=_MACRO_RATIO_DESC.format(label="蛋白質比例(%)"),
        examples=[20],
        json_schema_extra=omit_null_in_json_schema,
    )
    fat_ratio: int | None = Field(
        None,
        ge=0,
        le=100,
        description=_MACRO_RATIO_DESC.format(label="脂肪比例(%)"),
        examples=[30],
        json_schema_extra=omit_null_in_json_schema,
    )
    goal_type: BodyGoalType | None = Field(
        None,
        description=f"飲食目標 ({', '.join(f'{g.value}' for g in BodyGoalType)})",
        examples=[BodyGoalType.MAINTAIN],
        json_schema_extra=omit_null_in_json_schema,
    )
    calorie_offset: int | None = Field(
        None,
        ge=-2000,
        le=2000,
        description="每日熱量調整值 (kcal)，負值=減少、0=不調整、正值=增加",
        examples=[-250, 0, 300],
        json_schema_extra=omit_null_in_json_schema,
    )
    target_weight_kg: TargetWeightApiDecimal | None = Field(
        None,
        ge=20,
        le=300,
        description="目標體重 (kg)",
        examples=[65.0, 72.5],
    )
    preferences: UserPreferencesPatch | None = Field(
        None,
        description=(
            "UI 偏好設定（partial merge；diet_log.search_keywords、note.tag_shortcuts 為整包替換）。"
            "各層都不接受 null 與未知欄位，清空請送空陣列"
        ),
        json_schema_extra=omit_null_in_json_schema,
    )

    @field_validator("birthday")
    @classmethod
    def validate_birthday_not_in_future(cls, value: date | None) -> date | None:
        if value is not None and value > today_tpe():
            raise ValueError("生日不可晚於今日")
        return value

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> UserProfileUpdate:
        required_fields = ("carbs_ratio", "protein_ratio", "fat_ratio", "goal_type", "calorie_offset", "preferences")
        for field_name in required_fields:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} 不可設為 null")
        return self

    @model_validator(mode="after")
    def validate_macros_sum(self) -> UserProfileUpdate:
        if self.carbs_ratio is None and self.protein_ratio is None and self.fat_ratio is None:
            return self
        if self.carbs_ratio is None or self.protein_ratio is None or self.fat_ratio is None:
            raise ValueError("若要更新營養素比例，必須同時提供 carbs_ratio, protein_ratio 與 fat_ratio")
        total = self.carbs_ratio + self.protein_ratio + self.fat_ratio
        if total != 100:
            raise ValueError(f"三大營養素比例總和必須為 100% (當前輸入總和: {total}%)")
        return self


class UserProfileRead(AutoSchema):
    nickname: str | None = Field(None, description="暱稱")
    purpose: str | None = Field(None, description="使用目的")
    gender: Gender | None = Field(None, description="性別")
    birthday: date | None = Field(None, description="生日")
    avatar_url: str | None = Field(None, description="大頭貼連結")
    carbs_ratio: int = Field(..., description="碳水比例(%)")
    protein_ratio: int = Field(..., description="蛋白質比例(%)")
    fat_ratio: int = Field(..., description="脂肪比例(%)")
    goal_type: BodyGoalType = Field(..., description=f"飲食目標 ({', '.join(g.value for g in BodyGoalType)})")
    calorie_offset: int = Field(..., description="熱量缺口 (kcal)，負值=減重 / 0=維持 / 正值=增重")
    target_weight_kg: ApiDecimal | None = Field(None, description="目標體重 (kg)")
    preferences: UserPreferencesField

    @field_validator("preferences", mode="before")
    @classmethod
    def coerce_preferences(cls, value: object) -> object:
        if value is None:
            return {}
        return value


class UserRead(AutoSchema):
    id: int = Field(..., description="使用者 ID（供前端與 creator_id 等欄位比對身分用）")
    user_uuid: PublicUserUuid
    username: str | None = Field(None, description="使用者帳號")
    email: str = Field(..., description="電子信箱")
    is_active: bool = Field(..., description="帳號啟用狀態")
    role_name: RoleName = Field(..., description="角色名稱")
    active_modules: list[str] = Field(default_factory=list, description="已啟用的模組代碼列表")
    profile: UserProfileRead | None = Field(None, description="個人檔案")


class AvailableModuleRead(AutoSchema):
    code: str = Field(..., description="模組代碼", examples=["diet_log"])
    name: str = Field(..., description="模組名稱", examples=["飲食紀錄"])
    description: str | None = Field(None, description="功能介紹")
    current_status: Literal["none"] | ModuleAccessStatus = Field(
        "none",
        description="我的申請狀態 (none: 未申請, pending: 審核中, active: 已開通, rejected: 被拒, revoked: 已撤銷)",
    )


class ModuleApplyResult(AutoSchema):
    status: ModuleAccessStatus = Field(..., description=f"({'/'.join(ModuleAccessStatus)})")
    detail: str = Field(..., description="詳細說明文字")
