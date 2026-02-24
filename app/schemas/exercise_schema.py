from typing import Literal

from pydantic import Field

from app.schemas.base import AutoSchema

# ==========================================
#  [Request] 搜尋參數 (Query Params)
# ==========================================

class ExerciseSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 健身動作搜尋
    """
    keyword: str | None = Field(
        default=None,
        description="關鍵字搜尋 (會同時匹配名稱與部位)"
    )
    scope: Literal["all", "mine", "smart"] = Field(
        default="all",
        description="搜尋範圍策略: smart (混合), mine (僅限自己), all (全部公開)"
    )
    page: int = Field(
        default=1,
        ge=1,
        description="當前頁碼 (從 1 開始)"
    )
    per_page: int = Field(
        default=20,
        ge=1,
        le=100,
        description="每頁顯示筆數 (最大 100)"
    )
    sort_by: Literal["updated_at", "created_at", "name", "part", "type"] = Field(
        default="updated_at",
        description="排序基準欄位: type 會對應到資料庫的 exercise_type"
    )
    order: Literal["asc", "desc"] = Field(
        default="desc",
        description="排序方向"
    )


# ==========================================
#  [Request] 寫入/更新請求 (Input)
# ==========================================

class ExerciseCreate(AutoSchema):
    """
    [建立請求] 新增健身動作
    繼承 AutoSchema 可自動去除字串前後空白 (str_strip_whitespace=True)
    """
    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="動作名稱 (必填)",
        examples=["槓鈴臥推"]
    )
    part: str | None = Field(
        None,
        max_length=50,
        description="訓練部位",
        examples=["胸"]
    )
    exercise_type: str | None = Field(
        None,
        max_length=50,
        description="動作類型 (槓鈴/啞鈴/機械...)",
        examples=["槓鈴"]
    )
    description: str | None = Field(
        None,
        description="動作說明或備註"
    )
    # 注意：is_public, creator_id 這些通常由後端業務邏輯決定，不讓前端直接傳


class ExerciseUpdate(AutoSchema):
    """
    [更新請求] 修改動作資料 (全選填)
    """
    name: str | None = Field(None, max_length=100, description="動作名稱")
    part: str | None = Field(None, max_length=50, description="訓練部位")
    exercise_type: str | None = Field(None, max_length=50, description="動作類型")
    description: str | None = Field(None, description="動作說明或備註")


# ==========================================
#  [Response] 讀取回傳 (Output)
# ==========================================

class ExerciseRead(AutoSchema):
    """
    [回傳格式] 健身動作資料
    """
    id: int = Field(..., description="動作 ID")
    name: str = Field(..., description="動作名稱")
    part: str | None = Field(None, description="訓練部位")
    exercise_type: str | None = Field(None, description="動作類型")
    description: str | None = Field(None, description="動作說明或備註")

    # 權限與來源狀態
    is_public: bool = Field(..., description="是否公開至全域動作庫")
    creator_id: int | None = Field(None, description="建立者 ID")

    # 這是你在前面實作「Fork 機制」時非常重要的欄位
    parent_id: int | None = Field(None, description="來源動作 ID (若此動作是 Fork 來的)")
