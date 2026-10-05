from app.core.exceptions import NotFoundError
from app.features.coaching.repositories import CoachingRelationshipRepository
from app.features.coaching.schemas.relationship_schema import RelationshipListParams
from app.features.user.repositories import UserRepository
from app.shared.base_schema import PageData
from app.use_cases.coaching._views import counterpart_user_id, to_detail, to_summary
from app.use_cases.coaching.schemas import RelationshipDetailRead, RelationshipSummaryRead


class CoachingRelationshipQueryUseCase:
    """列出／查看本人參與的關係與對方最少身分；只需登入，不附任何訓練資料，不 commit。"""

    def __init__(self, relationship_repo: CoachingRelationshipRepository, user_repo: UserRepository) -> None:
        self.relationship_repo = relationship_repo
        self.user_repo = user_repo

    async def list_relationships(
        self,
        user_id: int,
        params: RelationshipListParams,
    ) -> PageData[RelationshipSummaryRead]:
        page_result = await self.relationship_repo.paginate_by_participant(
            user_id,
            role=params.as_role,
            state=params.state,
            page=params.page,
            per_page=params.per_page,
        )
        # 批次載入對方身分，避免逐筆查 User
        other_ids = [counterpart_user_id(item, user_id) for item in page_result.items]
        identities = await self.user_repo.map_public_identity_by_user_ids(other_ids)
        items = [to_summary(item, user_id, identities) for item in page_result.items]
        return PageData.from_pagination(page_result, items)

    async def get_relationship(self, user_id: int, relationship_id: int) -> RelationshipDetailRead:
        relationship = await self.relationship_repo.get_for_participant(relationship_id, user_id)
        if relationship is None:
            raise NotFoundError(message="找不到指導關係")
        identities = await self.user_repo.map_public_identity_by_user_ids([counterpart_user_id(relationship, user_id)])
        return to_detail(relationship, user_id, identities)
