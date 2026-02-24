from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.base import AutoSchema

# ==========================================
#  [Request] 搜尋參數 (Query Params)
# ==========================================

class WorkoutSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 訓練紀錄列表篩選
    """
    keyword: str | None = Field(
        default=None,
        description="模糊搜尋標題 (title) 或心得 (note)"
    )
    start_date: date | None = Field(
        default=None,
        description="起始日期 (YYYY-MM-DD)"
    )
    end_date: date | None = Field(
        default=None,
        description="結束日期 (YYYY-MM-DD)"
    )
    page: int = Field(
        default=1,
        ge=1,
        description="當前頁碼"
    )
    per_page: int = Field(
        default=20,
        ge=1,
        le=100,
        description="每頁顯示筆數"
    )


# ==========================================
#  [Shared] 基礎欄位 (Base)
#  用途：定義 Set 共用的屬性 (重量、次數、RPE)
# ==========================================

class WorkoutSetBase(BaseModel):
    """
    [基礎模型] 訓練組數共用欄位
    """
    set_order: int | None = Field(None, description="組數順序 (排序用)", examples=[1])
    weight: float = Field(default=0.0, ge=0, description="重量 (kg)", examples=[50.5])
    reps: int = Field(..., gt=0, description="次數 (必須大於 0)", examples=[10])
    rpe: float | None = Field(None, ge=0, le=10, description="自覺強度 (RPE 1-10)", examples=[8.0])
    rest_seconds: int | None = Field(None, ge=0, description="休息秒數", examples=[90])


# ==========================================
#  [Request] 寫入/更新請求 (Input)
# ==========================================

# --- Set Input ---
class WorkoutSetCreate(WorkoutSetBase):
    """
    [建立請求] 單一訓練組數
    通常不單獨使用，而是夾在 WorkoutSessionCreate 中作為列表傳入
    """
    exercise_id: int = Field(..., description="動作 ID (可以是公開庫或私有庫的 ID)")


# --- Session Input ---
class WorkoutSessionCreate(AutoSchema):
    """
    [建立請求] 訓練場次 (Aggregate Root)
    支援「一次性寫入」：同時建立場次與底下的多筆組數
    """
    title: str | None = Field(None, max_length=100, description="訓練標題", examples=["胸背超級組日"])
    note: str | None = Field(None, description="訓練心得/筆記")
    start_time: datetime = Field(..., description="開始時間")
    end_time: datetime | None = Field(None, description="結束時間")

    # 🔥 巢狀寫入：前端傳入一包 array，後端一次存進去
    sets: list[WorkoutSetCreate] = Field(
        default=[],
        description="本次訓練的所有組數明細"
    )


class WorkoutSessionUpdate(AutoSchema):
    """
    [更新請求] 修改訓練場次
    注意：對於 sets 的更新通常較為複雜 (新增/刪除/修改)，
    這裡採用「全量替換」或「差異更新」策略，視後端 Service 實作而定。
    """
    title: str | None = Field(None, max_length=100, description="訓練標題")
    note: str | None = Field(None, description="訓練心得")
    start_time: datetime | None = Field(None, description="開始時間")
    end_time: datetime | None = Field(None, description="結束時間")

    sets: list[WorkoutSetCreate] | None = Field(
        None,
        description="若提供此陣列，將會刪除舊有組數並完全覆蓋 (請謹慎使用)"
    )


# ==========================================
#  [Response] 讀取回傳 (Output)
# ==========================================

# --- Set Output ---
class WorkoutSetRead(WorkoutSetBase, AutoSchema):
    """
    [回傳格式] 訓練組數詳情
    包含扁平化的動作名稱，方便前端直接顯示，不用再拿 ID 去查表
    """
    id: int = Field(..., description="組數 ID")
    session_id: int = Field(..., description="所屬場次 ID")
    exercise_id: int = Field(..., description="動作 ID")

    # 🔥 Flattened Fields (來自關聯表 Exercise)
    # 這些欄位需在 Backend Model 使用 @property 或 Hybrid Property 關聯過來
    exercise_name: str | None = Field(None, description="動作名稱")
    exercise_part: str | None = Field(None, description="訓練部位")


# --- Session Output ---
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

    # 計算欄位 (Optional)
    total_volume: float | None = Field(None, description="總訓練量 (kg * reps)")
    duration_minutes: int | None = Field(None, description="訓練時長 (分)")

    # 🔥 巢狀讀取：自動載入關聯的組數
    sets: list[WorkoutSetRead] = Field(
        default=[],
        description="訓練組數清單 (已包含動作名稱等詳細資訊)"
    )
