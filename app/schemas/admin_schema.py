# app/schemas/admin_schema.py
from datetime import datetime

from pydantic import Field

from app.schemas.base import AutoSchema


# =========================
# System Module (系統模組)
# =========================
class SystemModuleCreate(AutoSchema):
    code: str = Field(..., description="系統模組唯一代碼 (建議使用小寫英文及底線)",
                      examples=["diet_log", "fitness_tracker"])
    name: str = Field(..., description="模組顯示名稱 (提供給前端顯示用)", examples=["飲食紀錄", "健身追蹤"])
    description: str | None = Field(None, description="模組的詳細功能說明", examples=["追蹤每日熱量與巨量營養素"])


class SystemModuleUpdate(AutoSchema):
    name: str | None = Field(None, description="模組顯示名稱", examples=["新版飲食紀錄"])
    description: str | None = Field(None, description="模組的詳細功能說明")
    is_active: bool | None = Field(None, description="全域啟用狀態。若設為 False，所有使用者皆無法使用此模組")


class SystemModuleRead(AutoSchema):
    id: int = Field(..., description="模組 ID")
    code: str = Field(..., description="系統模組唯一代碼")
    name: str = Field(..., description="模組顯示名稱")
    description: str | None = Field(None, description="模組的詳細功能說明")
    is_active: bool = Field(..., description="全域啟用狀態")


# =========================
# User Module Access (使用者授權)
# =========================
class UserModuleAccessRead(AutoSchema):
    id: int = Field(..., description="授權紀錄 ID")
    user_id: int = Field(..., description="申請者 ID")
    module_id: int = Field(..., description="對應的模組 ID")
    status: str = Field(..., description="授權狀態 (pending: 待審核, active: 啟用, rejected: 停用)")
    admin_note: str | None = Field(None, description="管理員審核備註")
    created_at: datetime = Field(..., description="紀錄建立時間")
    updated_at: datetime = Field(..., description="最後狀態更新時間")

    # --- 扁平化展示欄位 (來自關聯表) ---
    module_code: str = Field(..., description="模組代碼 (方便前端直接判斷)")
    module_name: str = Field(..., description="模組名稱 (方便前端直接顯示)")
    username: str | None = Field(None, description="申請者帳號")
    email: str = Field(..., description="申請者信箱")
