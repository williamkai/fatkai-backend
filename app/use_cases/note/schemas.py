from datetime import datetime

from pydantic import Field

from app.features.note.constants import NOTE_TAG_MAX_LENGTH
from app.features.note.schemas.note_schema import NoteFileRead, NoteTag
from app.shared.base_schema import AutoSchema
from app.shared.constants import ModuleCode
from app.shared.types import PublicUserUuid
from app.use_cases.note.constants import GuideTopic


class NotePublicSearchParams(AutoSchema):
    """公開筆記列表查詢參數（免登入）；固定只查 public，因此不提供 visibility（L-051）。"""

    keyword: str | None = Field(default=None, max_length=200, description="比對標題或內容（最多 200 字元）")
    tag: NoteTag | None = Field(default=None, description=f"精確標籤篩選，最多 {NOTE_TAG_MAX_LENGTH} 字元")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class NoteGuideParams(AutoSchema):
    """公開導覽文章查詢參數（免登入）；type 取自 ModuleCode（模組說明）或 GuideTopic（情境導覽），不接受任意 tag。"""

    type: ModuleCode | GuideTopic = Field(..., description="導覽類型：系統模組代碼（模組說明），或情境導覽主題")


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


class NoteAdminReviewParams(AutoSchema):
    """[搜尋參數封裝] Admin 公開申請審核佇列"""

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class NoteAdminReviewListRead(AutoSchema):
    """Admin 筆記管理列表項目（含作者 user_id；跨 feature 附上作者暱稱）；審核佇列與公開筆記瀏覽共用同一形狀。"""

    id: int = Field(..., description="筆記 ID")
    user_id: int = Field(..., description="作者 user_id（審核佇列語境下即申請者）")
    title: str = Field(..., description="筆記標題")
    tags: list[str] | None = Field(None, description="標籤列表")
    content_preview: str = Field(..., description="內容純文字摘要（約 80 字）")
    cover_image_url: str | None = Field(None, description="封面圖 URL（內文第一張 Markdown 圖片）")
    author_nickname: str | None = Field(None, description="作者 profile 暱稱；未設定則為 null")
    created_at: datetime = Field(..., description="筆記建立時間；審核佇列依此排序，駁回後重新申請不會更新（L-049）")
    updated_at: datetime = Field(..., description="最後更新時間")


class NoteAdminReviewDetailRead(AutoSchema):
    """Admin 審核用的待審筆記詳情（完整內容與附件；含跨 feature 作者暱稱）。"""

    id: int = Field(..., description="筆記 ID")
    user_id: int = Field(..., description="申請者 user_id")
    author_nickname: str | None = Field(None, description="作者 profile 暱稱；未設定則為 null")
    title: str = Field(..., description="筆記標題")
    content: str = Field(..., description="完整筆記內容（Markdown）")
    tags: list[str] | None = Field(None, description="標籤列表")
    created_at: datetime = Field(..., description="筆記建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    images: list[NoteFileRead] = Field(default_factory=list, description="全部關聯圖片資源")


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
    author_uuid: PublicUserUuid | None = Field(None, description="留言者的公開 user_uuid；匿名時固定為 null")
    author_nickname: str | None = Field(None, description="留言者目前的 profile 暱稱；匿名或未設定則為 null")
    content: str | None = Field(None, description="留言內容；已刪除則為 null")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class CommentThreadRead(AutoSchema):
    """頂層留言 + 其下回覆列表（列表 API 專用聚合形狀）。"""

    comment: CommentRead = Field(..., description="頂層留言")
    replies: list[CommentRead] = Field(default_factory=list, description="此頂層留言下的所有回覆")
