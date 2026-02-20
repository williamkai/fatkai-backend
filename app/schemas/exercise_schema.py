# app/schemas/exercise_schema.py
from pydantic import BaseModel, Field

from app.schemas.base import AutoSchema


# --- [Read] 讀取用的 Schema ---
class ExerciseRead(AutoSchema):
    """
    [回傳格式] 健身動作資料
    """
    id: int = Field(..., description="動作 ID")
    name: str = Field(..., description="動作名稱", examples=["槓鈴臥推"])
    part: str | None = Field(None, description="訓練部位", examples=["胸", "背", "腿"])
    exercise_type: str | None = Field(None, description="動作類型", examples=["槓鈴", "啞鈴", "機械", "徒手"])
    description: str | None = Field(None, description="動作說明或備註")

    # 權限與來源
    is_public: bool = Field(..., description="是否公開至全域動作庫")
    creator_id: int | None = Field(None, description="建立者 ID")
    parent_id: int | None = Field(None, description="來源動作 ID (Fork 來源)")


# --- [Create] 建立用的 Schema ---
class ExerciseCreate(BaseModel):
    """
    [建立請求] 新增健身動作
    """
    name: str = Field(..., min_length=1, max_length=100, description="動作名稱", examples=["槓鈴臥推"])
    part: str | None = Field(None, max_length=50, description="訓練部位", examples=["胸"])
    exercise_type: str | None = Field(None, max_length=50, description="動作類型", examples=["槓鈴"])
    description: str | None = Field(None, description="動作說明或備註")


# --- [Update] 更新用的 Schema ---
class ExerciseUpdate(BaseModel):
    """
    [更新請求] 修改動作資料 (全選填)
    """
    name: str | None = Field(None, max_length=100, description="動作名稱")
    part: str | None = Field(None, max_length=50, description="訓練部位")
    exercise_type: str | None = Field(None, max_length=50, description="動作類型")
    description: str | None = Field(None, description="動作說明或備註")
