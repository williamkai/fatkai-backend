from datetime import datetime
from typing import Literal, Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from app.features.fitness.constants import EXERCISE_DESCRIPTION_MAX_LENGTH
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import SearchScope
from app.shared.types import ClientUuid, SyncAfterId, validate_sync_cursor


class ExerciseSearchParams(AutoSchema):
    """[搜尋參數封裝] 健身動作搜尋"""

    keyword: str | None = Field(default=None, max_length=100, description="關鍵字搜尋 (會同時匹配名稱、部位與動作類型)")
    scope: SearchScope = Field(
        default=SearchScope.ALL,
        description=(
            "搜尋範圍策略（預設 all）：all=所有 Public 加上自己的 Private、"
            "mine=自己的 Private 加上自己建立且尚未被自己 Fork 的 Public、"
            "smart=自己的 Private 加上尚未被自己 Fork 的 Public、"
            "public=僅所有 Public（含自己建立的）、"
            "unused_public=尚未被自己 Fork 且自己的訓練紀錄從未引用的 Public"
        ),
    )
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    sort_by: Literal["updated_at", "created_at", "name", "part", "exercise_type"] = Field(
        default="updated_at", description="排序基準欄位"
    )
    order: Literal["asc", "desc"] = Field(default="desc", description="排序方向")
    mine_first: bool = Field(
        default=True,
        description=(
            "是否優先顯示自己的項目（預設 true）：smart 僅優先自己的 Private；"
            "all／mine 優先自己建立的項目；false 為混合排序；public／unused_public 範圍無效"
        ),
    )


class ExerciseSyncParams(AutoSchema):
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


class AdminExerciseSearchParams(AutoSchema):
    """[Admin 查詢參數] 全域健身動作搜尋"""

    keyword: str | None = Field(
        default=None,
        min_length=0,
        max_length=100,
        description="關鍵字搜尋 (會同時匹配名稱、部位與類型)",
    )
    is_public: bool | None = Field(default=None, description="公開狀態篩選；未提供時列出全部")
    creator_id: int | None = Field(default=None, ge=1, description="建立者 ID 篩選")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")
    sort_by: Literal["updated_at", "created_at", "name", "part", "exercise_type"] = Field(
        default="updated_at", description="排序基準欄位"
    )
    order: Literal["asc", "desc"] = Field(default="desc", description="排序方向")


class ExerciseCreate(AutoSchema):
    """[建立請求] 新增健身動作"""

    name: str = Field(..., min_length=1, max_length=100, description="動作名稱 (必填)", examples=["槓鈴臥推"])
    part: str | None = Field(None, max_length=50, description="訓練部位", examples=["胸"])
    exercise_type: str | None = Field(
        None, max_length=50, description="動作類型 (槓鈴/啞鈴/機械...)", examples=["槓鈴"]
    )
    description: str | None = Field(
        None,
        max_length=EXERCISE_DESCRIPTION_MAX_LENGTH,
        description=f"動作說明，最多 {EXERCISE_DESCRIPTION_MAX_LENGTH} 字元",
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)


class ExerciseUpdate(AutoSchema):
    """[更新請求] 修改動作資料 (全選填)"""

    name: str | None = Field(
        None, min_length=1, max_length=100, description="動作名稱", json_schema_extra=omit_null_in_json_schema
    )
    part: str | None = Field(None, max_length=50, description="訓練部位")
    exercise_type: str | None = Field(None, max_length=50, description="動作類型")
    description: str | None = Field(
        None,
        max_length=EXERCISE_DESCRIPTION_MAX_LENGTH,
        description=f"動作說明，最多 {EXERCISE_DESCRIPTION_MAX_LENGTH} 字元",
    )

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> ExerciseUpdate:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name 不可設為 null")
        return self


class ExerciseRead(AutoSchema):
    """[回傳格式] 健身動作資料"""

    id: int = Field(..., description="動作 ID")
    name: str = Field(..., description="動作名稱")
    part: str | None = Field(None, description="訓練部位")
    exercise_type: str | None = Field(None, description="動作類型")
    description: str | None = Field(None, description="動作說明或備註")
    is_public: bool = Field(..., description="是否公開至全域動作庫")
    creator_id: int | None = Field(None, description="建立者 ID")
    parent_id: int | None = Field(None, description="來源動作 ID (若此動作是 Fork 來的)")
    image_url: str | None = Field(None, description="代表圖片網址")
    client_uuid: ClientUuid
    updated_at: datetime = Field(..., description="最後更新時間 (UTC)，供 PWA 本地鏡像同步游標使用")


class ExerciseSyncRead(ExerciseRead):
    """[回傳格式] 增量同步專用；額外帶 deleted_at 讓裝置得知伺服器端的刪除。"""

    deleted_at: datetime | None = Field(
        None, description="刪除時間 (UTC)；非 None 代表這筆已被刪除，裝置應從本地鏡像移除"
    )


class ExerciseImageSyncResult(AutoSchema):
    """Public Exercise 代表圖片同步結果。"""

    updated_count: int = Field(..., ge=0, description="本次補上代表圖片的 Private Fork 數量")


class ExerciseImageBulkSyncResult(AutoSchema):
    """全部 Public Exercise 代表圖片批量同步結果。"""

    dry_run: bool = Field(..., description="是否僅預覽；true 時未寫入任何資料")
    updated_count: int = Field(..., ge=0, description="本次（或預覽時將會）補上代表圖片的 Private Fork 數量")
