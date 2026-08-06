from datetime import datetime

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import ModuleCode


class SyncStatusSubItem(AutoSchema):
    """[回傳格式] 單一子資源的同步檢查點；目前只有 Finance（底下 5 張獨立資料表）會用到，
    key 是 "account"／"category"／"budget"／"goal"／"transaction"。"""

    key: str
    latest_updated_at: datetime | None = Field(
        None, description="伺服器端此子資源目前最新的 updated_at（含軟刪除）；None 代表尚無資料"
    )


class SyncStatusItem(AutoSchema):
    """[回傳格式] 單一模組的同步檢查點"""

    module: ModuleCode
    latest_updated_at: datetime | None = Field(
        None, description="伺服器端此模組目前最新的 updated_at（含軟刪除）；None 代表尚無資料"
    )
    sub_items: list[SyncStatusSubItem] | None = Field(
        None,
        description="模組底下獨立子資源各自的檢查點；只有 Finance 這種一個 module code 對應多張表"
        "的模組才會有值，其餘模組維持 None，前端退回用上面的 latest_updated_at",
    )


class SyncStatusResponse(AutoSchema):
    """[回傳格式] 跨模組同步檢查點彙總；只包含使用者已開通且支援 PWA 增量同步的模組"""

    modules: list[SyncStatusItem]
