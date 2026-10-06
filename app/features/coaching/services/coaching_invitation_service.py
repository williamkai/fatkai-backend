import hashlib
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.features.coaching.constants import (
    COACHING_CONSENT_VERSION,
    INVALID_INVITATION_MESSAGE,
    INVITATION_MAX_PENDING,
    INVITATION_TTL_DAYS,
    InvitationStatus,
)
from app.features.coaching.models import CoachingInvitation
from app.features.coaching.repositories import CoachingInvitationRepository
from app.features.coaching.schemas.invitation_schema import InvitationCreated, InvitationListParams, InvitationRead
from app.shared.base_schema import PageData
from app.shared.security import generate_secure_token
from app.utils.date_utils import now_utc


class CoachingInvitationService:
    """教練私人邀請：建立、列表、撤銷；接受邀請的跨 feature 流程在 root Use Case 呼叫本 Service 的 uncommitted 入口。"""

    def __init__(self, session: AsyncSession, invitation_repo: CoachingInvitationRepository) -> None:
        self.session = session
        self.invitation_repo = invitation_repo

    async def create(self, coach_user_id: int) -> InvitationCreated:
        """建立邀請；待接受的邀請達上限回 409（並行建立可能略超過上限，屬可接受的低風險）。"""
        if await self.invitation_repo.count_pending(coach_user_id, now_utc()) >= INVITATION_MAX_PENDING:
            raise ConflictError(message=f"待接受的邀請已達 {INVITATION_MAX_PENDING} 份，請先撤銷不需要的邀請")
        token = generate_secure_token()
        invitation = await self.invitation_repo.create(
            {
                "coach_user_id": coach_user_id,
                "token_hash": self.hash_token(token),
                "expires_at": now_utc() + timedelta(days=INVITATION_TTL_DAYS),
                "consent_version": COACHING_CONSENT_VERSION,
            }
        )
        await self.session.commit()
        return InvitationCreated(**self._to_read(invitation).model_dump(), token=token)

    async def list_invitations(self, coach_user_id: int, params: InvitationListParams) -> PageData[InvitationRead]:
        page_result = await self.invitation_repo.paginate_by_coach(
            coach_user_id,
            status=params.status,
            now=now_utc(),
            page=params.page,
            per_page=params.per_page,
        )
        return PageData.from_pagination(page_result, [self._to_read(item) for item in page_result.items])

    async def revoke(self, coach_user_id: int, invitation_id: int) -> InvitationRead:
        """撤銷自己未接受的邀請；重複撤銷回原狀態（冪等），已接受則 409。"""
        invitation = await self.invitation_repo.get_owned(invitation_id, coach_user_id, for_update=True)
        if invitation is None:
            raise NotFoundError(message="找不到邀請")
        if invitation.accepted_at is not None:
            raise ConflictError(message="邀請已被接受，請改為解除關係")
        if invitation.revoked_at is None:
            await self.invitation_repo.update_instance(invitation, {"revoked_at": now_utc()})
            await self.session.commit()
        return self._to_read(invitation)

    async def get_for_use(self, token: str, *, for_update: bool = False) -> CoachingInvitation:
        """依 token 取邀請；未知 token 與其他無效情況同一個 404，不洩漏狀態。"""
        invitation = await self.invitation_repo.get_by_token_hash(self.hash_token(token), for_update=for_update)
        if invitation is None:
            raise NotFoundError(message=INVALID_INVITATION_MESSAGE)
        return invitation

    def ensure_pending(self, invitation: CoachingInvitation) -> None:
        """只有待接受的邀請可預覽／接受；已撤銷、已到期、已被使用皆回同一個 404。"""
        if self.derive_status(invitation, now_utc()) is not InvitationStatus.PENDING:
            raise NotFoundError(message=INVALID_INVITATION_MESSAGE)

    @staticmethod
    def accepted_relationship_id_for(invitation: CoachingInvitation, user_id: int) -> int | None:
        """同一人重送已成功的接受：回原關係ID；他人（含未接受）回 None，呼叫端再走正常驗證。"""
        if invitation.accepted_by_user_id == user_id:
            return invitation.relationship_id
        return None

    @staticmethod
    def ensure_consent_current(invitation: CoachingInvitation, consent_version: int) -> None:
        if invitation.consent_version != consent_version:
            raise ConflictError(message="同意內容已更新，請重新確認後再接受")

    @staticmethod
    def ensure_not_self(invitation: CoachingInvitation, trainee_user_id: int) -> None:
        if invitation.coach_user_id == trainee_user_id:
            raise BusinessError(message="不可接受自己發出的邀請")

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def derive_status(invitation: CoachingInvitation, now: datetime) -> InvitationStatus:
        """狀態推導順序固定：已接受 → 已撤銷 → 已到期 → 待接受，使到期不影響已成立的關係。"""
        if invitation.accepted_at is not None:
            return InvitationStatus.ACCEPTED
        if invitation.revoked_at is not None:
            return InvitationStatus.REVOKED
        if invitation.expires_at <= now:
            return InvitationStatus.EXPIRED
        return InvitationStatus.PENDING

    async def _mark_accepted_uncommitted(
        self,
        invitation: CoachingInvitation,
        trainee_user_id: int,
        relationship_id: int,
    ) -> None:
        """消耗邀請；只 flush，commit 由呼叫的 Use Case 與建立關係一起進行。"""
        await self.invitation_repo.update_instance(
            invitation,
            {
                "accepted_by_user_id": trainee_user_id,
                "accepted_at": now_utc(),
                "relationship_id": relationship_id,
            },
        )

    @classmethod
    def _to_read(cls, invitation: CoachingInvitation) -> InvitationRead:
        return InvitationRead(
            id=invitation.id,
            status=cls.derive_status(invitation, now_utc()),
            consent_version=invitation.consent_version,
            expires_at=invitation.expires_at,
            created_at=invitation.created_at,
            accepted_at=invitation.accepted_at,
            revoked_at=invitation.revoked_at,
            relationship_id=invitation.relationship_id,
        )
