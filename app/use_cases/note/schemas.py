from datetime import datetime

from pydantic import Field

from app.features.note.schemas.note_schema import NoteSearchParams
from app.shared.base_schema import AutoSchema
from app.shared.types import PublicUserUuid


class NotePublicSearchParams(NoteSearchParams):
    """公開筆記列表查詢參數（免登入）。"""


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


class CommentRead(AutoSchema):
    """單則留言（頂層留言或回覆皆用同一形狀；含跨 feature 作者公開識別資訊）。"""

    id: int = Field(..., description="留言 ID")
    note_id: int = Field(..., description="所屬筆記 ID")
    parent_comment_id: int | None = Field(None, description="回覆對象的頂層留言 ID；頂層留言為 null")
    is_anonymous: bool = Field(..., description="是否匿名顯示")
    is_deleted: bool = Field(..., description="是否已刪除；已刪除時 content 為 null，但仍保留在留言串中的原位置")
    author_uuid: PublicUserUuid | None = Field(
        None, description="留言者的公開 UUID；匿名則為 null。前端可比對自己的 user_uuid 判斷是否為本人留言"
    )
    author_nickname: str | None = Field(None, description="留言者目前的 profile 暱稱；匿名或未設定則為 null")
    content: str | None = Field(None, description="留言內容；已刪除則為 null")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class CommentThreadRead(AutoSchema):
    """頂層留言 + 其下回覆列表（列表 API 專用聚合形狀）。"""

    comment: CommentRead = Field(..., description="頂層留言")
    replies: list[CommentRead] = Field(default_factory=list, description="此頂層留言下的所有回覆")
