from datetime import datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field

from app.shared.base_schema import AutoSchema
from app.shared.constants import NoteVisibility
from app.shared.types import ClientUuid

NoteVisibilityValue = Literal["private", "public"]


class NotePublicSearchParams(AutoSchema):
    """
    [搜尋參數] 公開筆記列表（免登入）
    """

    keyword: str | None = Field(default=None, description="搜尋標題或內容")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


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
    tags: list[str] = Field(default_factory=list, description="標籤列表", examples=[["python", "fastapi"]])
    visibility: NoteVisibilityValue = Field(
        default=NoteVisibility.PRIVATE.value,
        description="可見性：private（私人，預設）、public（全站公開意圖）",
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)


class NoteUpdate(AutoSchema):
    """
    [更新請求] 修改筆記內容 (全選填)
    """

    title: str | None = Field(None, max_length=200, description="筆記標題")
    content: str | None = Field(None, description="筆記內容 (若修改內容，系統會自動同步圖片附件關聯)")
    tags: list[str] | None = Field(None, description="標籤列表 (全量覆蓋)")
    visibility: NoteVisibilityValue | None = Field(
        default=None,
        description="可見性：private、public",
    )


class NoteFileRead(AutoSchema):
    """
    [子組件] 筆記內關聯的圖片資源
    """

    url: str = Field(..., description="檔案對外公開連結")
    filename: str | None = Field(None, description="原始檔案名稱")
    file_type: str | None = Field(None, description="檔案類型 (MIME Type)")


class NotePublicFileRead(AutoSchema):
    """
    [子組件] 公開筆記關聯圖片（不回傳原始檔名）
    """

    url: str = Field(..., description="檔案對外公開連結")
    file_type: str | None = Field(None, description="檔案類型 (MIME Type)")


class NoteListRead(AutoSchema):
    """
    [回傳格式] 筆記列表摘要（不含完整 content 與 images）
    """

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    tags: list[str] | None = Field(None, description="標籤列表")
    visibility: str = Field(..., description="可見性：private | profile | public")
    content_preview: str = Field(..., description="內容純文字摘要（約 80 字）")
    cover_image_url: str | None = Field(None, description="封面圖 URL（內文第一張 Markdown 圖片）")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class NotePublicListRead(AutoSchema):
    """
    [回傳格式] 公開筆記列表摘要（免登入）
    """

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
    """
    [回傳格式] 公開筆記（免登入可讀）
    """

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    content: str = Field(..., description="筆記內容")
    tags: list[str] | None = Field(None, description="標籤列表")
    author_nickname: str | None = Field(None, description="作者 profile 暱稱；未設定則為 null（公開 API 不回傳帳號）")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    images: list[NotePublicFileRead] = Field(default_factory=list, description="關聯圖片資源")


class NoteRead(AutoSchema):
    """
    [回傳格式] 筆記詳細資訊 (包含關聯的圖片列表)
    """

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    content: str = Field(..., description="筆記內容")
    tags: list[str] | None = Field(None, description="標籤列表")
    visibility: str = Field(..., description="可見性：private | profile | public")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    images: list[NoteFileRead] = Field(default_factory=list, description="關聯圖片資源")
