from app.features.coaching.constants import COACHING_CONSENT_ITEMS, RelationshipRole
from app.features.coaching.models import CoachingRelationship
from app.features.user.repositories import PublicUserIdentity
from app.use_cases.coaching.schemas import CounterpartRead, RelationshipDetailRead, RelationshipSummaryRead


def counterpart_user_id(relationship: CoachingRelationship, viewer_id: int) -> int:
    """以請求者視角回傳關係中的另一方 user_id。"""
    if relationship.coach_user_id == viewer_id:
        return relationship.trainee_user_id
    return relationship.coach_user_id


def to_counterpart(identity: PublicUserIdentity) -> CounterpartRead:
    return CounterpartRead(user_uuid=identity.user_uuid, nickname=identity.nickname)


def to_summary(
    relationship: CoachingRelationship,
    viewer_id: int,
    identities: dict[int, PublicUserIdentity],
) -> RelationshipSummaryRead:
    my_role = RelationshipRole.COACH if relationship.coach_user_id == viewer_id else RelationshipRole.TRAINEE
    return RelationshipSummaryRead(
        id=relationship.id,
        my_role=my_role,
        counterpart=to_counterpart(identities[counterpart_user_id(relationship, viewer_id)]),
        consent_version=relationship.consent_version,
        created_at=relationship.created_at,
        ended_at=relationship.ended_at,
        is_active=relationship.ended_at is None,
    )


def to_detail(
    relationship: CoachingRelationship,
    viewer_id: int,
    identities: dict[int, PublicUserIdentity],
) -> RelationshipDetailRead:
    summary = to_summary(relationship, viewer_id, identities)
    return RelationshipDetailRead(
        **summary.model_dump(),
        consent_items=list(COACHING_CONSENT_ITEMS[relationship.consent_version]),
    )
