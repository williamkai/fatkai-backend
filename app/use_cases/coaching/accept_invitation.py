from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.features.coaching.constants import INVALID_INVITATION_MESSAGE
from app.features.coaching.models import CoachingRelationship
from app.features.coaching.repositories import CoachingRelationshipRepository
from app.features.coaching.schemas.invitation_schema import InvitationAcceptBody
from app.features.coaching.services import CoachingInvitationService, CoachingRelationshipService
from app.features.user.repositories import UserRepository
from app.features.user.services.module_availability_service import ModuleAvailabilityService
from app.shared.constants import ModuleCode
from app.shared.security import TokenUser
from app.use_cases.coaching._views import counterpart_user_id, to_detail
from app.use_cases.coaching.schemas import RelationshipDetailRead


class AcceptInvitationUseCase:
    """學員接受邀請：鎖邀請、查教練當下資格、建立關係並消耗邀請，單次 commit（ADR-0011、known-design §78）。"""

    def __init__(  # noqa: PLR0913
        self,
        session: AsyncSession,
        invitation_service: CoachingInvitationService,
        relationship_service: CoachingRelationshipService,
        relationship_repo: CoachingRelationshipRepository,
        user_repo: UserRepository,
        availability: ModuleAvailabilityService,
    ) -> None:
        self.session = session
        self.invitation_service = invitation_service
        self.relationship_service = relationship_service
        self.relationship_repo = relationship_repo
        self.user_repo = user_repo
        self.availability = availability

    async def execute(self, current_user: TokenUser, body: InvitationAcceptBody) -> RelationshipDetailRead:
        trainee_id = current_user.user_id
        if not current_user.is_admin:
            await self.availability.ensure_available((ModuleCode.FITNESS_COACHING,))
        invitation = await self.invitation_service.get_for_use(body.token, for_update=True)

        # 同一人重送：回原關係目前狀態，不重驗期限／資格，也不復活已解除的關係
        replay_id = self.invitation_service.accepted_relationship_id_for(invitation, trainee_id)
        if replay_id is not None:
            replayed = await self.relationship_repo.get_for_participant(replay_id, trainee_id)
            if replayed is None:
                raise NotFoundError(message=INVALID_INVITATION_MESSAGE)
            return await self._to_detail(replayed, trainee_id)

        self.invitation_service.ensure_pending(invitation)
        self.invitation_service.ensure_not_self(invitation, trainee_id)
        self.invitation_service.ensure_consent_current(invitation, body.consent_version)
        await self._ensure_coach_eligible(invitation.coach_user_id)

        relationship = await self.relationship_service._create_uncommitted(
            invitation.coach_user_id, trainee_id, invitation.consent_version
        )
        await self.invitation_service._mark_accepted_uncommitted(invitation, trainee_id, relationship.id)
        await self.session.commit()
        return await self._to_detail(relationship, trainee_id)

    async def _ensure_coach_eligible(self, coach_user_id: int) -> None:
        """教練資格只在接受時查一次；已被撤銷的教練不能再綁新學員，對外與無效邀請同一個 404。"""
        eligibility = await self.user_repo.get_module_eligibility(coach_user_id, ModuleCode.FITNESS_COACHING)
        if eligibility is None or not eligibility.is_eligible:
            raise NotFoundError(message=INVALID_INVITATION_MESSAGE)

    async def _to_detail(self, relationship: CoachingRelationship, viewer_id: int) -> RelationshipDetailRead:
        other_id = counterpart_user_id(relationship, viewer_id)
        identities = await self.user_repo.map_public_identity_by_user_ids([other_id])
        return to_detail(relationship, viewer_id, identities)
