# app/schemas/workout_schema.py
import datetime

from pydantic import BaseModel, Field

from app.schemas.base import AutoSchema


# ==========================================
#  Workout Set (訓練組數 - 從表)
# ==========================================
class WorkoutSetBase(BaseModel):
    set_order: int | None = Field(None, description="組數順序",examples=[1])
    weight: float = Field(default=0.0, description="重量 (kg)", examples=[50.5])
    reps: int = Field(..., description="次數", examples=[10])
    rpe: float | None = Field(None, description="自覺強度 (RPE 1-10)", examples=[8.0])
    rest_seconds: int | None = Field(None, description="休息秒數", examples=[90])


class WorkoutSetCreate(WorkoutSetBase):
    """建立組數用的 Schema"""
    exercise_id: int = Field(..., description="動作 ID (可以是公開庫或私有庫的 ID)")


class WorkoutSetRead(WorkoutSetBase, AutoSchema):
    """讀取組數用的 Schema"""
    id: int
    session_id: int
    exercise_id: int
    # 來自 Model @property 的扁平化資料
    exercise_name: str
    exercise_part: str | None


# ==========================================
#  Workout Session (訓練場次 - 主表)
# ==========================================
class WorkoutSessionCreate(BaseModel):
    """建立訓練場次 (支援一次傳入所有組數)"""
    title: str | None = Field(None, description="訓練標題", examples=["胸背超級組日"])
    note: str | None = Field(None, description="訓練心得")
    start_time: datetime.datetime = Field(..., description="開始時間")
    end_time: datetime.datetime | None = Field(None, description="結束時間")

    # 🔥 巢狀結構：一次接收多組訓練明細
    sets: list[WorkoutSetCreate] = Field(default=[], description="訓練組數明細清單")


class WorkoutSessionUpdate(BaseModel):
    """修改訓練場次基本資訊 (支援組數全量替換)"""
    title: str | None = None
    note: str | None = None
    start_time: datetime.datetime | None = None
    end_time: datetime.datetime | None = None

    # 🔥 新增這個欄位：允許前端傳入全新的組數陣列
    sets: list[WorkoutSetCreate] | None = Field(
        default=None,
        description="若提供此陣列，將會刪除舊有組數並完全覆蓋"
    )

class WorkoutSessionRead(AutoSchema):
    """讀取訓練場次 (包含內部所有組數)"""
    id: int
    user_id: int
    title: str | None
    note: str | None
    start_time: datetime.datetime
    end_time: datetime.datetime | None

    # 🔥 巢狀結構：自動載入關聯的組數
    sets: list[WorkoutSetRead]
