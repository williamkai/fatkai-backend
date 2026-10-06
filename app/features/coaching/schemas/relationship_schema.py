from datetime import datetime

from pydantic import Field

from app.features.coaching.constants import RelationshipRole, RelationshipState
from app.shared.base_schema import AutoSchema


class RelationshipRead(AutoSchema):
    id: int
    consent_version: int
    created_at: datetime
    ended_at: datetime | None


class RelationshipListParams(AutoSchema):
    as_role: RelationshipRole | None = Field(
        default=None,
        description="以哪一方身分列出：coach（我是教練）或 trainee（我是學員）；不帶則兩個方向都列",
    )
    state: RelationshipState | None = Field(default=None, description="active 有效、ended 已解除；不帶則全部")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁筆數 (最大 100)")
