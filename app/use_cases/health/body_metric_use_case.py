from sqlalchemy.ext.asyncio import AsyncSession

from app.features.health.schemas.body_metric_schema import (
    BodyMetricCreate,
    BodyMetricRead,
    BodyMetricUpdate,
)
from app.features.health.services import BodyMetricService
from app.features.health.types import BodyMetricProfileContext
from app.features.user.models import User
from app.features.user.repositories import UserRepository
from app.shared.constants import BodyGoalType, Gender
from app.shared.security import TokenUser


class BodyMetricUseCase:
    """協調 UserRepository（取得使用者資料）與 BodyMetricService（體態業務邏輯）。"""

    def __init__(
        self,
        session: AsyncSession,
        user_repo: UserRepository,
        body_metric_service: BodyMetricService,
    ) -> None:
        self.session = session
        self.user_repo = user_repo
        self.body_metric_service = body_metric_service

    async def create_log(self, user_id: int, obj_in: BodyMetricCreate) -> BodyMetricRead:
        user = await self.user_repo.get_with_profile_by_id(user_id=user_id)
        profile = self._to_health_profile_context(user)
        log = await self.body_metric_service._create_log_uncommitted(user_id, profile, obj_in)
        await self.session.commit()
        return BodyMetricRead.model_validate(log)

    async def update_log(self, log_id: int, current_user: TokenUser, obj_in: BodyMetricUpdate) -> BodyMetricRead:
        user = await self.user_repo.get_with_profile_by_id(user_id=current_user.user_id)
        profile = self._to_health_profile_context(user)
        log = await self.body_metric_service._update_log_uncommitted(
            log_id,
            current_user.user_id,
            obj_in,
            profile,
        )
        await self.session.commit()
        return BodyMetricRead.model_validate(log)

    @staticmethod
    def _to_health_profile_context(user: User) -> BodyMetricProfileContext:
        profile = user.profile
        if profile is None:
            return BodyMetricProfileContext(
                gender=None,
                birthday=None,
                goal_type=BodyGoalType.MAINTAIN,
                calorie_offset=0,
            )
        return BodyMetricProfileContext(
            gender=Gender(profile.gender) if profile.gender is not None else None,
            birthday=profile.birthday,
            goal_type=BodyGoalType(profile.goal_type),
            calorie_offset=profile.calorie_offset,
        )
