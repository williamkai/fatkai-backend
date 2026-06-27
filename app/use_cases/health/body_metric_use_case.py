from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricRead,
    BodyMetricUpdate,
)
from app.features.health.services import BodyMetricService
from app.features.user.repositories import UserRepository
from app.shared.security import TokenUser


class BodyMetricUseCase:
    """協調 UserRepository（取得使用者資料）與 BodyMetricService（體態業務邏輯）。"""

    def __init__(
        self,
        user_repo: UserRepository,
        body_metric_service: BodyMetricService,
    ) -> None:
        self.user_repo = user_repo
        self.body_metric_service = body_metric_service

    async def create_log(self, user_id: int, obj_in: BodyMetricCreate) -> BodyMetricRead:
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        return await self.body_metric_service.create_log(user=user, obj_in=obj_in)

    async def update_log(self, log_id: int, current_user: TokenUser, obj_in: BodyMetricUpdate) -> BodyMetricRead:
        user = await self.user_repo.get_with_profile_by_id(user_id=current_user.user_id)
        return await self.body_metric_service.update_log(
            log_id=log_id, current_user=current_user, obj_in=obj_in, user=user
        )
