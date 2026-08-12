from pydantic import Field

from app.features.note.constants import COMMENT_CONTENT_MAX_LENGTH
from app.shared.base_schema import AutoSchema


class CommentCreate(AutoSchema):
    """
    [建立請求] 新增留言（頂層留言或回覆）
    """

    content: str = Field(..., min_length=1, max_length=COMMENT_CONTENT_MAX_LENGTH, description="留言內容")
    parent_comment_id: int | None = Field(
        default=None,
        description="回覆對象；須為同一篇筆記下的頂層留言 id，留空代表建立頂層留言（不支援回覆的回覆）",
    )
    is_anonymous: bool = Field(default=False, description="是否匿名顯示；系統仍會記錄真實使用者供後台追溯")


class CommentUpdate(AutoSchema):
    """
    [更新請求] 修改留言內容（僅本人可修改；不可變更 is_anonymous 或回覆對象）
    """

    content: str = Field(..., min_length=1, max_length=COMMENT_CONTENT_MAX_LENGTH, description="留言內容")


class CommentListParams(AutoSchema):
    """
    [查詢參數封裝] 留言列表分頁
    """

    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(
        default=20, ge=1, le=100, description="每頁頂層留言筆數 (最大 100)；回覆會一併回傳，不列入分頁計數"
    )
