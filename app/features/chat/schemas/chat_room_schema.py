from datetime import datetime

from pydantic import Field, model_validator

from app.features.chat.constants import CHAT_ROOM_NAME_MAX_LENGTH, CHAT_ROOM_PASSWORD_MIN_LENGTH
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.types import BcryptPassword


class ChatRoomCreate(AutoSchema):
    """[建立請求] 建立聊天室；非公開房間必須設定密碼"""

    name: str = Field(..., min_length=1, max_length=CHAT_ROOM_NAME_MAX_LENGTH, description="房間名稱")
    is_public: bool = Field(default=False, description="是否公開（免密碼即可加入）")
    password: BcryptPassword | None = Field(
        default=None,
        min_length=CHAT_ROOM_PASSWORD_MIN_LENGTH,
        description="加入密碼；公開房間可留空，非公開房間必填",
    )

    @model_validator(mode="after")
    def _validate_password_required(self) -> ChatRoomCreate:
        if not self.is_public and not self.password:
            raise ValueError("非公開房間必須設定密碼")
        if self.is_public and self.password:
            raise ValueError("公開房間不需要設定密碼")
        return self


class ChatRoomListItemRead(AutoSchema):
    """[列表回應] 單一房間摘要"""

    id: int = Field(..., description="房間 ID")
    name: str = Field(..., description="房間名稱")
    is_public: bool = Field(..., description="是否公開")
    member_count: int = Field(..., description="累計加入過的成員數")
    online_count: int = Field(..., description="目前在線人數（即時計數，非持久資料）")
    created_at: datetime = Field(..., description="建立時間")


class ChatRoomDetailRead(AutoSchema):
    """[詳情回應] 進房前查詢：房間資訊 + 目前登入者的會員狀態"""

    id: int = Field(..., description="房間 ID")
    name: str = Field(..., description="房間名稱")
    is_public: bool = Field(..., description="是否公開")
    member_count: int = Field(..., description="累計加入過的成員數")
    online_count: int = Field(..., description="目前在線人數（不重複計算同一人開多個分頁）")
    online_user_ids: list[int] = Field(
        ..., description="目前在線的使用者 id 清單；僅有效成員、房主或 Admin 可見，其他使用者為空清單"
    )
    is_member: bool = Field(..., description="目前登入者是否已是成員")
    is_owner: bool = Field(..., description="目前登入者是否為房主；前端據此決定是否顯示刪房/踢人等管理操作")
    is_banned: bool = Field(..., description="目前登入者是否已被移出此聊天室；true 時前端不應顯示密碼輸入")
    my_display_name: str | None = Field(None, description="目前登入者在此房間的顯示名稱；尚未設定則為 null")


class ChatRoomOnlineCountChanged(AutoSchema):
    """[WS 推播] 即時在線狀態變動；有連線建立或中斷時發送，前端可直接用這兩個欄位更新畫面"""

    online_count: int = Field(..., description="目前在線人數（不重複計算同一人開多個分頁）")
    online_user_ids: list[int] = Field(..., description="目前在線的使用者 id 清單")


class ChatRoomUpdate(AutoSchema):
    """[更新請求] 修改房間設定；僅房主／admin 可用，PATCH 語意，未帶的欄位不變動"""

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=CHAT_ROOM_NAME_MAX_LENGTH,
        description="房間名稱；不修改則留空",
        json_schema_extra=omit_null_in_json_schema,
    )
    password: BcryptPassword | None = Field(
        default=None,
        min_length=CHAT_ROOM_PASSWORD_MIN_LENGTH,
        description="新的加入密碼；不修改則留空，僅非公開房間可設定",
        json_schema_extra=omit_null_in_json_schema,
    )

    @model_validator(mode="after")
    def _reject_explicit_null_fields(self) -> ChatRoomUpdate:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name 不可設為 null")
        if "password" in self.model_fields_set and self.password is None:
            raise ValueError("password 不可設為 null")
        return self


class ChatRoomListParams(AutoSchema):
    """[查詢參數封裝] 房間列表分頁"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁房間數 (最大 100)")
