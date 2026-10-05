from datetime import datetime

from pydantic import Field

from app.features.coaching.constants import InvitationStatus
from app.shared.base_schema import AutoSchema


class InvitationRead(AutoSchema):
    """教練自己的邀請（不含 token，原 token 只在建立時顯示一次）。"""

    id: int
    status: InvitationStatus = Field(description="由欄位推導：accepted → revoked → expired → pending")
    consent_version: int
    expires_at: datetime
    created_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    relationship_id: int | None = Field(description="接受後成立的指導關係ID；未接受為 null")


class InvitationCreated(InvitationRead):
    """建立邀請的回應；token 只出現這一次，遺失請撤銷後重建。"""

    token: str = Field(description="一次性分享 token，請放在 URL fragment 分享，不要放進 query")


class InvitationListParams(AutoSchema):
    status: InvitationStatus | None = Field(default=None, description="依狀態篩選")
    page: int = Field(default=1, ge=1, description="當前頁碼 (從 1 開始)")
    per_page: int = Field(default=20, ge=1, le=100, description="每頁筆數 (最大 100)")


class InvitationTokenBody(AutoSchema):
    """預覽邀請；token 走 body，不進 URL 與日誌。"""

    token: str = Field(min_length=16, max_length=128, description="邀請 token")


class InvitationAcceptBody(InvitationTokenBody):
    """接受邀請；必須帶預覽時看到的同意版本，文案更新後須重新確認。"""

    consent_version: int = Field(ge=1, description="學員看到並同意的同意文案版本")
