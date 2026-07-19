from datetime import datetime

from pydantic import Field

from app.shared.base_schema import AutoSchema


class NotePublicSearchParams(AutoSchema):
    """公開筆記列表查詢參數（免登入）。"""

    keyword: str | None = Field(default=None, max_length=200, description="搜尋標題或內容（最多 200 字元）")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class NotePublicFileRead(AutoSchema):
    """公開筆記關聯圖片（不回傳原始檔名）。"""

    url: str = Field(..., description="檔案對外公開連結")
    file_type: str | None = Field(None, description="檔案類型 (MIME Type)")


class NotePublicListRead(AutoSchema):
    """公開筆記列表摘要（免登入；含跨 feature 作者暱稱）。"""

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    tags: list[str] | None = Field(None, description="標籤列表")
    visibility: str = Field(..., description="可見性：private | profile | public")
    content_preview: str = Field(..., description="內容純文字摘要（約 80 字）")
    cover_image_url: str | None = Field(None, description="封面圖 URL（內文第一張 Markdown 圖片）")
    author_nickname: str | None = Field(None, description="作者 profile 暱稱；未設定則為 null")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class NotePublicRead(AutoSchema):
    """公開筆記詳情（免登入；含跨 feature 作者暱稱）。"""

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    content: str = Field(..., description="筆記內容")
    tags: list[str] | None = Field(None, description="標籤列表")
    author_nickname: str | None = Field(None, description="作者 profile 暱稱；未設定則為 null（公開 API 不回傳帳號）")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    images: list[NotePublicFileRead] = Field(default_factory=list, description="關聯圖片資源")
