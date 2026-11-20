from collections.abc import Callable
from typing import Annotated, Protocol

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.postgres import get_db
from app.features.chat.repositories import ChatMessageRepository, ChatRoomMemberRepository, ChatRoomRepository
from app.features.coaching.repositories import (
    CoachingInvitationRepository,
    CoachingRelationshipRepository,
    TrainingOverrideRepository,
    TrainingProgramRepository,
    TrainingTemplateRepository,
)
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteRepository,
    DateInviteResponseRepository,
    DateLocationRepository,
)
from app.features.file.repositories import FileResourceRepository
from app.features.finance.repositories import (
    FinanceAccountRepository,
    FinanceBudgetRepository,
    FinanceCategoryRepository,
    FinanceCreditCardSettingsRepository,
    FinanceGoalRepository,
    FinanceSyncStatusRepo,
    FinanceTransactionRepository,
)
from app.features.fitness.repositories import (
    ExerciseRepository,
    WorkoutSessionRepository,
    WorkoutSetRepository,
)
from app.features.health.repositories import BodyMetricLogRepository
from app.features.image_transform.repositories import ImageTransformJobRepository, ImageTransformStyleRepository
from app.features.life_calculator.repositories import LifeCalculatorPersonRepository, LifeGoalRepository
from app.features.note.repositories import CommentRepository, NoteFileAttachmentRepository, NoteRepository
from app.features.notification.repositories import PushSubscriptionRepository
from app.features.nutrition.repositories import (
    DietLogRepository,
    FoodCategoryRepository,
    FoodItemRepository,
    FoodVendorRepository,
    RecommendationBlocklistRepository,
)
from app.features.shop.repositories import (
    OrderRepository,
    PaymentRepository,
    ProductCategoryRepository,
    ProductImageRepository,
    ProductRepository,
    ProductVariantRepository,
    ShippingAddressRepository,
    ShippingMethodRepository,
)
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
    UserSocialAccountRepository,
)
from app.shared.base_repository import BaseRepository


class _RepoConstructor[T](Protocol):
    def __call__(self, db: AsyncSession) -> T: ...


def get_repo[T: BaseRepository](repo_class: _RepoConstructor[T]) -> Callable[[AsyncSession], T]:
    """泛型 Repo 依賴工廠"""

    def _get_repo(db: Annotated[AsyncSession, Depends(get_db)]) -> T:
        return repo_class(db)

    return _get_repo


UserRepoDep = Annotated[UserRepository, Depends(get_repo(UserRepository))]
RoleRepoDep = Annotated[UserRoleRepository, Depends(get_repo(UserRoleRepository))]
SystemModuleRepoDep = Annotated[SystemModuleRepository, Depends(get_repo(SystemModuleRepository))]
UserModuleAccessRepoDep = Annotated[UserModuleAccessRepository, Depends(get_repo(UserModuleAccessRepository))]
DietLogRepoDep = Annotated[DietLogRepository, Depends(get_repo(DietLogRepository))]
FoodItemRepoDep = Annotated[FoodItemRepository, Depends(get_repo(FoodItemRepository))]
FoodVendorRepoDep = Annotated[FoodVendorRepository, Depends(get_repo(FoodVendorRepository))]
FoodCategoryRepoDep = Annotated[FoodCategoryRepository, Depends(get_repo(FoodCategoryRepository))]
RecommendationBlocklistRepoDep = Annotated[
    RecommendationBlocklistRepository, Depends(get_repo(RecommendationBlocklistRepository))
]
ExerciseRepoDep = Annotated[ExerciseRepository, Depends(get_repo(ExerciseRepository))]
WorkoutSessionRepoDep = Annotated[WorkoutSessionRepository, Depends(get_repo(WorkoutSessionRepository))]
WorkoutSetRepoDep = Annotated[WorkoutSetRepository, Depends(get_repo(WorkoutSetRepository))]
FileResourceRepoDep = Annotated[FileResourceRepository, Depends(get_repo(FileResourceRepository))]
NoteRepoDep = Annotated[NoteRepository, Depends(get_repo(NoteRepository))]
NoteFileAttachmentRepoDep = Annotated[NoteFileAttachmentRepository, Depends(get_repo(NoteFileAttachmentRepository))]
CommentRepoDep = Annotated[CommentRepository, Depends(get_repo(CommentRepository))]
BodyMetricRepoDep = Annotated[BodyMetricLogRepository, Depends(get_repo(BodyMetricLogRepository))]
LifeCalculatorPersonRepoDep = Annotated[
    LifeCalculatorPersonRepository, Depends(get_repo(LifeCalculatorPersonRepository))
]
LifeGoalRepoDep = Annotated[LifeGoalRepository, Depends(get_repo(LifeGoalRepository))]
UserSocialAccountRepoDep = Annotated[UserSocialAccountRepository, Depends(get_repo(UserSocialAccountRepository))]
FinanceAccountRepoDep = Annotated[FinanceAccountRepository, Depends(get_repo(FinanceAccountRepository))]
FinanceCategoryRepoDep = Annotated[FinanceCategoryRepository, Depends(get_repo(FinanceCategoryRepository))]
FinanceCreditCardSettingsRepoDep = Annotated[
    FinanceCreditCardSettingsRepository,
    Depends(get_repo(FinanceCreditCardSettingsRepository)),
]
FinanceTransactionRepoDep = Annotated[FinanceTransactionRepository, Depends(get_repo(FinanceTransactionRepository))]
FinanceBudgetRepoDep = Annotated[FinanceBudgetRepository, Depends(get_repo(FinanceBudgetRepository))]
FinanceGoalRepoDep = Annotated[FinanceGoalRepository, Depends(get_repo(FinanceGoalRepository))]
ChatRoomRepoDep = Annotated[ChatRoomRepository, Depends(get_repo(ChatRoomRepository))]
ChatRoomMemberRepoDep = Annotated[ChatRoomMemberRepository, Depends(get_repo(ChatRoomMemberRepository))]
ChatMessageRepoDep = Annotated[ChatMessageRepository, Depends(get_repo(ChatMessageRepository))]
PushSubscriptionRepoDep = Annotated[PushSubscriptionRepository, Depends(get_repo(PushSubscriptionRepository))]
DateLocationRepoDep = Annotated[DateLocationRepository, Depends(get_repo(DateLocationRepository))]
DateInviteRepoDep = Annotated[DateInviteRepository, Depends(get_repo(DateInviteRepository))]
DateInviteLocationRepoDep = Annotated[DateInviteLocationRepository, Depends(get_repo(DateInviteLocationRepository))]
DateInviteGuestRepoDep = Annotated[DateInviteGuestRepository, Depends(get_repo(DateInviteGuestRepository))]
DateInviteResponseRepoDep = Annotated[DateInviteResponseRepository, Depends(get_repo(DateInviteResponseRepository))]
CoachingInvitationRepoDep = Annotated[CoachingInvitationRepository, Depends(get_repo(CoachingInvitationRepository))]
CoachingRelationshipRepoDep = Annotated[
    CoachingRelationshipRepository, Depends(get_repo(CoachingRelationshipRepository))
]
TrainingTemplateRepoDep = Annotated[TrainingTemplateRepository, Depends(get_repo(TrainingTemplateRepository))]
TrainingProgramRepoDep = Annotated[TrainingProgramRepository, Depends(get_repo(TrainingProgramRepository))]
TrainingOverrideRepoDep = Annotated[TrainingOverrideRepository, Depends(get_repo(TrainingOverrideRepository))]
ImageTransformJobRepoDep = Annotated[ImageTransformJobRepository, Depends(get_repo(ImageTransformJobRepository))]
ImageTransformStyleRepoDep = Annotated[ImageTransformStyleRepository, Depends(get_repo(ImageTransformStyleRepository))]


def _get_finance_sync_status_repo(  # noqa: PLR0913
    account_repo: FinanceAccountRepoDep,
    category_repo: FinanceCategoryRepoDep,
    budget_repo: FinanceBudgetRepoDep,
    goal_repo: FinanceGoalRepoDep,
    transaction_repo: FinanceTransactionRepoDep,
) -> FinanceSyncStatusRepo:
    """FinanceSyncStatusRepo 聚合多張 Finance 資料表，不是單一 (db) 建構的 BaseRepository，
    不套用泛型 get_repo 工廠。"""
    return FinanceSyncStatusRepo(
        account_repo=account_repo,
        category_repo=category_repo,
        budget_repo=budget_repo,
        goal_repo=goal_repo,
        transaction_repo=transaction_repo,
    )


FinanceSyncStatusRepoDep = Annotated[FinanceSyncStatusRepo, Depends(_get_finance_sync_status_repo)]
ProductCategoryRepoDep = Annotated[ProductCategoryRepository, Depends(get_repo(ProductCategoryRepository))]
ProductRepoDep = Annotated[ProductRepository, Depends(get_repo(ProductRepository))]
ProductVariantRepoDep = Annotated[ProductVariantRepository, Depends(get_repo(ProductVariantRepository))]
ProductImageRepoDep = Annotated[ProductImageRepository, Depends(get_repo(ProductImageRepository))]
ShippingMethodRepoDep = Annotated[ShippingMethodRepository, Depends(get_repo(ShippingMethodRepository))]
ShippingAddressRepoDep = Annotated[ShippingAddressRepository, Depends(get_repo(ShippingAddressRepository))]
OrderRepoDep = Annotated[OrderRepository, Depends(get_repo(OrderRepository))]
PaymentRepoDep = Annotated[PaymentRepository, Depends(get_repo(PaymentRepository))]
