from datetime import datetime

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import ModuleCode


class SyncStatusItem(AutoSchema):
    """[回傳格式] 單一模組的同步檢查點"""

    module: ModuleCode
    latest_updated_at: datetime | None = Field(
        None, description="伺服器端此模組目前最新的 updated_at（含軟刪除）；None 代表尚無資料"
    )


class SyncStatusResponse(AutoSchema):
    """[回傳格式] 跨模組同步檢查點彙總；只包含使用者已開通且支援 PWA 增量同步的模組"""

    modules: list[SyncStatusItem]
