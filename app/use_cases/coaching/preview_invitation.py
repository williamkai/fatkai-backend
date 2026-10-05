from app.core.exceptions import NotFoundError
from app.features.coaching.constants import COACHING_CONSENT_ITEMS, INVALID_INVITATION_MESSAGE
from app.features.coaching.schemas.invitation_schema import InvitationTokenBody
from app.features.coaching.services import CoachingInvitationService
from app.features.user.repositories import UserRepository
from app.features.user.services.module_availability_service import ModuleAvailabilityService
from app.shared.constants import ModuleCode
from app.shared.security import TokenUser
from app.use_cases.coaching._views import to_counterpart
from app.use_cases.coaching.schemas import InvitationPreviewRead


class PreviewInvitationUseCase:
    """預覽邀請：協調 coaching 邀請與 user 的教練資格查詢；純讀取，不消耗邀請。"""

    def __init__(
        self,
        invitation_service: CoachingInvitationService,
        user_repo: UserRepository,
        availability: ModuleAvailabilityService,
    ) -> None:
        self.invitation_service = invitation_service
        self.user_repo = user_repo
        self.availability = availability

    async def execute(self, current_user: TokenUser, body: InvitationTokenBody) -> InvitationPreviewRead:
        if not current_user.is_admin:
            await self.availability.ensure_available((ModuleCode.FITNESS_COACHING,))
        invitation = await self.invitation_service.get_for_use(body.token)
        self.invitation_service.ensure_pending(invitation)
        self.invitation_service.ensure_not_self(invitation, current_user.user_id)

        eligibility = await self.user_repo.get_module_eligibility(invitation.coach_user_id, ModuleCode.FITNESS_COACHING)
        if eligibility is None or not eligibility.is_eligible:
            raise NotFoundError(message=INVALID_INVITATION_MESSAGE)

        identities = await self.user_repo.map_public_identity_by_user_ids([invitation.coach_user_id])
        return InvitationPreviewRead(
            coach=to_counterpart(identities[invitation.coach_user_id]),
            expires_at=invitation.expires_at,
            consent_version=invitation.consent_version,
            consent_items=list(COACHING_CONSENT_ITEMS[invitation.consent_version]),
        )
