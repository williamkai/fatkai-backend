from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.features.note.constants import (
    NOTE_ATTACHMENT_MAX_ITEMS,
    NOTE_CONTENT_MAX_LENGTH,
    NOTE_TAG_MAX_ITEMS,
    NOTE_TAG_MAX_LENGTH,
)
from app.features.note.utils.file_urls import ensure_note_attachment_limit
from app.shared.base_schema import AutoSchema, omit_null_in_json_schema
from app.shared.constants import NoteVisibility
from app.shared.types import ClientUuid

NoteVisibilityValue = Literal["private", "public"]

NoteTag = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=NOTE_TAG_MAX_LENGTH,
    ),
]


class NoteSearchParams(AutoSchema):
    """
    [搜尋參數封裝] 筆記列表搜尋
    """

    keyword: str | None = Field(default=None, max_length=200, description="搜尋標題或內容（最多 200 字元）")
    tag: NoteTag | None = Field(
        default=None,
        description=f"精確標籤搜尋，最多 {NOTE_TAG_MAX_LENGTH} 字元",
    )
    visibility: NoteVisibility | None = Field(
        default=None,
        description="過濾可見性；不帶此參數則回傳本人全部筆記（private/public/pending/rejected）",
    )
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁顯示筆數 (最大 100)")


class NoteCreate(AutoSchema):
    """
    [建立請求] 新增個人筆記
    """

    title: str = Field(..., min_length=1, max_length=200, description="筆記標題", examples=["FastAPI 學習筆記"])
    content: str = Field(
        ...,
        max_length=NOTE_CONTENT_MAX_LENGTH,
        description=(
            f"筆記內容，支援 Markdown 或 HTML 格式；"
            f"最多 {NOTE_CONTENT_MAX_LENGTH} 字元，"
            f"最多引用 {NOTE_ATTACHMENT_MAX_ITEMS} 個唯一本站檔案 URL"
        ),
    )
    tags: list[NoteTag] = Field(
        default_factory=list,
        max_length=NOTE_TAG_MAX_ITEMS,
        description=(f"標籤列表，最多 {NOTE_TAG_MAX_ITEMS} 個；每個標籤最多 {NOTE_TAG_MAX_LENGTH} 字元"),
        examples=[["python", "fastapi"]],
    )
    visibility: NoteVisibilityValue = Field(
        default=NoteVisibility.PRIVATE.value,
        description=(
            "可見性：private（私人，預設）、public（申請公開；非 Admin 送出後會先變成 "
            "pending 等待審核，Admin 送出則直接生效）"
        ),
    )
    client_uuid: ClientUuid = Field(default_factory=uuid4)

    @field_validator("content")
    @classmethod
    def validate_attachment_limit(cls, value: str) -> str:
        return ensure_note_attachment_limit(value)


class NoteUpdate(AutoSchema):
    """
    [更新請求] 修改筆記內容 (全選填)
    """

    title: str | None = Field(
        None, min_length=1, max_length=200, description="筆記標題", json_schema_extra=omit_null_in_json_schema
    )
    content: str | None = Field(
        None,
        max_length=NOTE_CONTENT_MAX_LENGTH,
        description=(
            f"筆記內容；若修改內容，最多 {NOTE_CONTENT_MAX_LENGTH} 字元，"
            f"系統會自動同步最多 {NOTE_ATTACHMENT_MAX_ITEMS} 個唯一本站檔案 URL"
        ),
        json_schema_extra=omit_null_in_json_schema,
    )
    tags: list[NoteTag] | None = Field(
        None,
        max_length=NOTE_TAG_MAX_ITEMS,
        description=(f"標籤列表，全量覆蓋；最多 {NOTE_TAG_MAX_ITEMS} 個；每個標籤最多 {NOTE_TAG_MAX_LENGTH} 字元"),
    )
    visibility: NoteVisibilityValue | None = Field(
        default=None,
        description=(
            "可見性：private（設回私人）、public（申請公開；非 Admin 送出後會先變成 "
            "pending 等待審核，已核准公開者再次送出 public 不會重新觸發審核）"
        ),
        json_schema_extra=omit_null_in_json_schema,
    )

    @field_validator("content")
    @classmethod
    def validate_attachment_limit(cls, value: str | None) -> str | None:
        return ensure_note_attachment_limit(value) if value is not None else None

    @model_validator(mode="after")
    def reject_required_field_nulls(self) -> NoteUpdate:
        for field_name in ("title", "content", "visibility"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} 不可設為 null")
        return self


class NoteFileRead(AutoSchema):
    """
    [子組件] 筆記內關聯的圖片資源
    """

    url: str = Field(..., description="檔案對外公開連結")
    filename: str | None = Field(None, description="原始檔案名稱")
    file_type: str | None = Field(None, description="檔案類型 (MIME Type)")


class NoteListRead(AutoSchema):
    """
    [回傳格式] 筆記列表摘要（不含完整 content 與 images）
    """

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    tags: list[str] | None = Field(None, description="標籤列表")
    visibility: str = Field(..., description="可見性：private | profile | public | pending | rejected")
    content_preview: str = Field(..., description="內容純文字摘要（約 80 字）")
    cover_image_url: str | None = Field(None, description="封面圖 URL（內文第一張 Markdown 圖片）")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")


class NoteRead(AutoSchema):
    """
    [回傳格式] 筆記詳細資訊 (包含關聯的圖片列表)
    """

    id: int = Field(..., description="筆記 ID")
    title: str = Field(..., description="筆記標題")
    content: str = Field(..., description="筆記內容")
    tags: list[str] | None = Field(None, description="標籤列表")
    visibility: str = Field(..., description="可見性：private | profile | public | pending | rejected")
    created_at: datetime = Field(..., description="建立時間")
    updated_at: datetime = Field(..., description="最後更新時間")
    images: list[NoteFileRead] = Field(default_factory=list, description="關聯圖片資源")
