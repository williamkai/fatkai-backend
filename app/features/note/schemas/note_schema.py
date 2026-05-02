from datetime import datetime
from uuid import uuid4

from pydantic import Field

from app.shared.base_schema import AutoSchema


class NoteSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 筆記列表搜尋
    """

    keyword: str | None = Field(default=None, description="搜尋標題、內容或標籤")
    tag: str | None = Field(default=None, description="精確標籤搜尋 (完整標籤名稱)")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class NoteCreate(AutoSchema):
    """
    [建立請求] 新增個人筆記
    """

    title: str = Field(..., max_length=200, description="筆記標題", examples=["FastAPI 學習筆記"])
    content: str = Field(..., description="筆記內容 (支援 Markdown 或 HTML 格式，可包含圖片 URL)")
    tags: list[str] = Field(default=[], description="標籤列表", examples=[["python", "fastapi"]])
    client_uuid: str = Field(default_factory=lambda: str(uuid4()), description="客戶端唯一識別碼（Android 離線同步用）")


class NoteUpdate(AutoSchema):
    """
    [更新請求] 修改筆記內容 (全選填)
    """

    title: str | None = Field(None, max_length=200, description="筆記標題")
    content: str | None = Field(None, description="筆記內容 (若修改內容，系統會自動掃描並綁定新加入的圖片)")
    tags: list[str] | None = Field(None, description="標籤列表 (全量覆蓋)")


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
    tags: list[str] | None = Field(None, description="標籤列表")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    images: list[NoteFileRead] = Field(default=[], description="關聯圖片資源")
