# app/schemas/note_schema.py
from datetime import datetime

from pydantic import Field

from app.schemas.base import AutoSchema

# ==========================================
#  [Request] 搜尋參數 (Query Params)
# ==========================================


class NoteSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 筆記列表搜尋
    """

    keyword: str | None = Field(default=None, description="搜尋標題、內容或標籤")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


# ==========================================
#  [Request] 寫入/更新請求 (Input)
# ==========================================


class NoteCreate(AutoSchema):
    """
    [建立請求] 新增個人筆記
    """

    title: str = Field(..., max_length=200, description="筆記標題", examples=["FastAPI 學習筆記"])
    content: str = Field(..., description="筆記內容 (支援 Markdown 或 HTML 格式，可包含圖片 URL)")
    tags: str | None = Field(
        None, max_length=255, description="標籤 (建議以逗號分隔，如: python,fastapi)", examples=["python,fastapi"]
    )


class NoteUpdate(AutoSchema):
    """
    [更新請求] 修改筆記內容 (全選填)
    """

    title: str | None = Field(None, max_length=200, description="筆記標題")
    content: str | None = Field(None, description="筆記內容 (若修改內容，系統會自動掃描並綁定新加入的圖片)")
    tags: str | None = Field(None, max_length=255, description="標籤 (逗號分隔)")


# ==========================================
#  [Response] 讀取回傳 (Output)
# ==========================================


class NoteFileRead(AutoSchema):
    """
    [子組件] 筆記內關聯的圖片資源
    """

    url: str = Field(..., description="檔案對外公開連結")
    filename: str | None = Field(None, description="原始檔案名稱")
    file_type: str | None = Field(None, description="檔案類型 (MIME Type)")


class NoteRead(AutoSchema):
    """
    [回傳格式] 筆記詳細資訊 (包含關聯的圖片列表)
    """

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    content: str = Field(..., description="筆記內容")
    tags: str | None = Field(None, description="標籤")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")

    # 🔥 自動帶出關聯的圖片資訊 (對應 Model 的 images)
    images: list[NoteFileRead] = Field(default=[], description="此筆記內實際參照到的圖片資源列表")
