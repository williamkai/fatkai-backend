from datetime import date
from decimal import Decimal
from uuid import uuid4

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import ActivityLevel, BodyGoalType


class BodyMetricSearchParams(AutoSchema):
    """[搜尋參數封裝] 身體數據紀錄列表搜尋"""

    start_date: date | None = Field(default=None, title="起始日期", description="格式: YYYY-MM-DD")
    end_date: date | None = Field(default=None, title="結束日期", description="格式: YYYY-MM-DD")
    page: int = Field(default=1, ge=1, title="頁碼")
    per_page: int = Field(default=20, ge=1, le=100, title="每頁筆數")


class BodyMetricLatestParams(AutoSchema):
    """[搜尋參數封裝] 取得最新身體數據快照"""

    as_of_date: date | None = Field(
        default=None,
        title="基準日期",
        description="尋找此日期(含)以前的最新紀錄。未填則預設為台北曆日今日",
        examples=["2026-04-01"],
    )


class BodyMetricCreate(AutoSchema):
    """
    [新增請求] 建立身體數據紀錄
    前端只需傳入實測數據，BMR 與 TDEE 由後端 Service 自動計算。
    """

    record_date: date | None = Field(None, description="測量日期 (未填則預設為台北曆日今日)")
    weight: Decimal = Field(..., gt=0, description="體重 (kg)", examples=[Decimal("70.50")])
    height: Decimal | None = Field(None, gt=0, description="身高 (cm)", examples=[Decimal("175.00")])
    body_fat: Decimal | None = Field(None, ge=0, le=100, description="體脂率 (%)", examples=[Decimal("15.50")])
    activity_level: ActivityLevel | None = Field(
        None,
        description="活動量等級",
        examples=[ActivityLevel.MODERATE],
    )
    client_uuid: str = Field(default_factory=lambda: str(uuid4()), description="客戶端唯一識別碼（Android 離線同步用）")


class BodyMetricUpdate(AutoSchema):
    """
    [更新請求] 修改身體數據紀錄
    更新體重或活動量時，系統會自動重算 BMR 與 TDEE。
    """

    record_date: date | None = Field(None, description="修改測量日期")
    weight: Decimal | None = Field(None, gt=0, description="體重 (kg)")
    height: Decimal | None = Field(None, gt=0, description="身高 (cm)")
    body_fat: Decimal | None = Field(None, ge=0, le=100, description="體脂率 (%)")
    activity_level: ActivityLevel | None = Field(None, description="活動量等級")


class BodyMetricRead(AutoSchema):
    """[回傳格式] 單筆身體數據紀錄詳情"""

    id: int = Field(..., description="紀錄 ID (用於更新/刪除 API)")
    record_date: date = Field(..., description="測量日期")
    weight: Decimal = Field(..., description="體重 (kg)")
    height: Decimal | None = Field(None, description="身高 (cm)")
    body_fat: Decimal | None = Field(None, description="體脂率 (%)")
    activity_level: ActivityLevel | None = Field(
        None, description=f"活動量等級 ({', '.join(f'{a.value}={a.label}' for a in ActivityLevel)})"
    )
    bmr: Decimal | None = Field(None, description="基礎代謝率 (kcal)")
    tdee: Decimal | None = Field(None, description="總熱量消耗 (kcal)")
    goal_type: BodyGoalType = Field(
        BodyGoalType.MAINTAIN,
        description=f"飲食目標快照 ({', '.join(g.value for g in BodyGoalType)})",
    )
    calorie_offset: int = Field(0, description="熱量缺口快照 (kcal)")
    target_calories: Decimal | None = Field(
        None,
        description="目標熱量 (kcal) = max(TDEE + calorie_offset, BMR)；TDEE 不可計算時為 None",
    )
