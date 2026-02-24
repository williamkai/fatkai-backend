from datetime import date

from pydantic import EmailStr, Field

from app.schemas.base import AutoSchema

# ==========================================
#  [Request] 使用者請求 (Input)
#  用途：註冊、修改資料
# ==========================================

class UserCreate(AutoSchema):
    """
    [註冊請求] 建立新使用者
    通常用於公開的註冊 API (POST /auth/register 或 POST /users/)
    """
    username: str = Field(
        ...,
        min_length=3,
        max_length=50,
        description="使用者帳號 (必須唯一，建議使用英數組合)",
        examples=["fatkai"]
    )
    email: EmailStr = Field(
        ...,
        description="電子信箱 (系統通知與找回密碼用)",
        examples=["kai@example.com"]
    )
    password: str = Field(
        ...,
        min_length=6,
        description="登入密碼 (明碼，後端會自動雜湊加密)",
        examples=["password123"]
    )


class UserProfileUpdate(AutoSchema):
    """
    [更新請求] 使用者修改自己的個人資料 (PATCH /users/me/profile)
    注意：這裡不包含帳號密碼修改，僅限於個資
    """
    nickname: str | None = Field(
        None,
        max_length=50,
        description="顯示暱稱",
        examples=["凱哥"]
    )
    purpose: str | None = Field(
        None,
        max_length=500,
        description="使用目的/自我介紹",
        examples=["為了備戰健美比賽"]
    )
    gender: str | None = Field(
        None,
        pattern="^(M|F|O)$",  # 正則限制：M(男), F(女), O(其他)
        description="性別 (M: Male, F: Female, O: Other)",
        examples=["M"]
    )
    birthday: date | None = Field(
        None,
        description="生日 (用於計算年齡與代謝率)",
        examples=["1995-05-20"]
    )
    avatar_url: str | None = Field(
        None,
        description="大頭貼連結 (通常由上傳 API 回傳 URL 後填入)",
        examples=["https://cdn.example.com/avatar/123.jpg"]
    )


# ==========================================
#  [Response] 使用者回傳 (Output)
#  用途：查詢個人資訊、列表顯示
# ==========================================

class UserProfileRead(AutoSchema):
    """
    [子組件] 個人檔案詳情
    通常不單獨使用，而是被嵌入在 UserRead 中
    """
    nickname: str | None = Field(None, description="暱稱")
    purpose: str | None = Field(None, description="使用目的")
    gender: str | None = Field(None, description="性別")
    birthday: date | None = Field(None, description="生日")
    avatar_url: str | None = Field(None, description="大頭貼連結")


class UserRead(AutoSchema):
    """
    [完整回傳] 使用者公開資訊 (Aggregate Root)
    前端呼叫 GET /users/me 時取得的主要物件，包含帳號狀態與個人檔案。
    """
    id: int = Field(..., description="使用者內部 ID (資料庫 Primary Key)")
    user_uuid: str = Field(..., description="使用者公開 UUID (用於外部參照)")
    username: str = Field(..., description="使用者帳號")
    email: str = Field(..., description="電子信箱")
    is_active: bool = Field(..., description="帳號啟用狀態")

    # 角色資訊 (扁平化顯示)
    role_name: str = Field(..., description="角色名稱 (admin / user / guest)")

    # 🔥 巢狀結構：一次把 Profile 帶出來，前端不用打兩次 API
    profile: UserProfileRead | None = Field(
        None,
        description="詳細個人檔案 (若未設定則可能為 null)"
    )


class AvailableModuleRead(AutoSchema):
    """
    [模組回傳] 系統模組狀態 (用於模組廣場 /user/modules)
    """
    code: str = Field(..., description="模組代碼", examples=["diet_log"])
    name: str = Field(..., description="模組名稱", examples=["飲食紀錄"])
    description: str | None = Field(None, description="功能介紹")

    # 這是動態計算欄位，告訴使用者他對這個模組的權限狀態
    current_status: str = Field(
        "none",
        description="我的申請狀態 (none: 未申請, pending: 審核中, active: 已開通, rejected: 被拒)"
    )
