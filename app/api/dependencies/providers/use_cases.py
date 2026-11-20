from typing import Annotated

from fastapi import Depends

from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.auth.use_cases import CompleteRegistrationUseCase, SocialLoginUseCase
from app.features.date_invite.use_cases import FinalizeDateInviteUseCase
from app.features.finance.use_cases import (
    CloseFinanceAccountUseCase,
    GetFinanceDashboardUseCase,
    GetFinanceReportUseCase,
    PartitionFinanceAccountUseCase,
)
from app.features.fitness.use_cases import (
    GetWorkoutDashboardUseCase,
    GetWorkoutFilterMetadataUseCase,
    ManageOwnExerciseImageUseCase,
    ManagePublicExerciseImageUseCase,
)
from app.features.nutrition.use_cases import (
    ImportFoodCatalogUseCase,
    ManageOwnFoodItemImageUseCase,
    ManagePublicFoodItemImageUseCase,
    RecommendFoodUseCase,
)
from app.features.shop.use_cases.checkout import CheckoutUseCase
from app.features.user.use_cases import UpdateSystemModuleUseCase
from app.use_cases import (
    GetAppOptionsUseCase,
    GetDailyDashboardUseCase,
    GetEnergyBalanceInsightsUseCase,
    GetSyncStatusUseCase,
)
from app.use_cases.admin import AdminPermissionChangeUseCase
from app.use_cases.chat import KickMemberUseCase, NotifyOfflineMembersUseCase
from app.use_cases.coaching import (
    AcceptInvitationUseCase,
    CoachingRelationshipQueryUseCase,
    GetMyTrainingUseCase,
    GetWorkoutDraftUseCase,
    PreviewInvitationUseCase,
    TraineeWorkoutLogUseCase,
    TrainingContentQueryUseCase,
    TrainingOverrideWriteUseCase,
    TrainingProgramWriteUseCase,
    TrainingTemplateWriteUseCase,
)
from app.use_cases.file import AdminFileUseCase
from app.use_cases.health import BodyMetricUseCase, GetWeightTrendUseCase
from app.use_cases.image_transform.delete_image_transform import DeleteImageTransformUseCase
from app.use_cases.note import CommentUseCase, PublicNoteUseCase

from .core import DBSessionDep, RedisDep
from .repos import (
    BodyMetricRepoDep,
    ChatRoomMemberRepoDep,
    CoachingRelationshipRepoDep,
    CommentRepoDep,
    DateLocationRepoDep,
    DietLogRepoDep,
    ExerciseRepoDep,
    FileResourceRepoDep,
    FinanceCategoryRepoDep,
    FinanceSyncStatusRepoDep,
    FinanceTransactionRepoDep,
    FoodCategoryRepoDep,
    FoodItemRepoDep,
    FoodVendorRepoDep,
    ImageTransformJobRepoDep,
    NoteFileAttachmentRepoDep,
    NoteRepoDep,
    OrderRepoDep,
    ProductImageRepoDep,
    ProductVariantRepoDep,
    ShippingAddressRepoDep,
    ShippingMethodRepoDep,
    TrainingOverrideRepoDep,
    TrainingProgramRepoDep,
    TrainingTemplateRepoDep,
    UserRepoDep,
    UserSocialAccountRepoDep,
    WorkoutSessionRepoDep,
)
from .services import (
    AdminServiceDep,
    AuthServiceDep,
    BodyMetricServiceDep,
    ChatRoomServiceDep,
    CoachingInvitationServiceDep,
    CoachingRelationshipServiceDep,
    CommentServiceDep,
    DateInviteServiceDep,
    FileServiceDep,
    FinanceAccountServiceDep,
    FinanceBudgetServiceDep,
    FinanceGoalServiceDep,
    FinanceTransactionServiceDep,
    GoogleOAuthServiceDep,
    ModuleAvailabilityServiceDep,
    NotificationServiceDep,
    PermissionEpochServiceDep,
    TrainingOverrideServiceDep,
    TrainingProgramServiceDep,
    TrainingTemplateServiceDep,
    UserProvisioningServiceDep,
)


def get_app_options_use_case() -> GetAppOptionsUseCase:
    return GetAppOptionsUseCase()


GetAppOptionsUseCaseDep = Annotated[GetAppOptionsUseCase, Depends(get_app_options_use_case)]


def get_daily_dashboard_use_case(
    diet_log_repo: DietLogRepoDep,
    body_metric_repo: BodyMetricRepoDep,
    user_repo: UserRepoDep,
) -> GetDailyDashboardUseCase:
    return GetDailyDashboardUseCase(
        diet_log_repo=diet_log_repo,
        body_metric_repo=body_metric_repo,
        user_repo=user_repo,
    )


GetDailyDashboardUseCaseDep = Annotated[GetDailyDashboardUseCase, Depends(get_daily_dashboard_use_case)]


def get_energy_balance_insights_use_case(
    user_repo: UserRepoDep,
    diet_log_repo: DietLogRepoDep,
    body_metric_repo: BodyMetricRepoDep,
) -> GetEnergyBalanceInsightsUseCase:
    return GetEnergyBalanceInsightsUseCase(
        user_repo=user_repo,
        diet_log_repo=diet_log_repo,
        body_metric_repo=body_metric_repo,
    )


GetEnergyBalanceInsightsUseCaseDep = Annotated[
    GetEnergyBalanceInsightsUseCase, Depends(get_energy_balance_insights_use_case)
]


def get_sync_status_use_case(  # noqa: PLR0913
    body_metric_repo: BodyMetricRepoDep,
    food_item_repo: FoodItemRepoDep,
    exercise_repo: ExerciseRepoDep,
    diet_log_repo: DietLogRepoDep,
    workout_session_repo: WorkoutSessionRepoDep,
    finance_sync_status_repo: FinanceSyncStatusRepoDep,
) -> GetSyncStatusUseCase:
    return GetSyncStatusUseCase(
        body_metric_repo=body_metric_repo,
        food_item_repo=food_item_repo,
        exercise_repo=exercise_repo,
        diet_log_repo=diet_log_repo,
        workout_session_repo=workout_session_repo,
        finance_sync_status_repo=finance_sync_status_repo,
    )


GetSyncStatusUseCaseDep = Annotated[GetSyncStatusUseCase, Depends(get_sync_status_use_case)]


def get_workout_filter_metadata_use_case(
    workout_session_repo: WorkoutSessionRepoDep,
) -> GetWorkoutFilterMetadataUseCase:
    return GetWorkoutFilterMetadataUseCase(
        workout_session_repo=workout_session_repo,
    )


GetWorkoutFilterMetadataUseCaseDep = Annotated[
    GetWorkoutFilterMetadataUseCase, Depends(get_workout_filter_metadata_use_case)
]


def get_workout_dashboard_use_case(
    workout_session_repo: WorkoutSessionRepoDep,
) -> GetWorkoutDashboardUseCase:
    return GetWorkoutDashboardUseCase(
        workout_session_repo=workout_session_repo,
    )


GetWorkoutDashboardUseCaseDep = Annotated[GetWorkoutDashboardUseCase, Depends(get_workout_dashboard_use_case)]


def get_body_metric_use_case(
    session: DBSessionDep,
    user_repo: UserRepoDep,
    body_metric_service: BodyMetricServiceDep,
) -> BodyMetricUseCase:
    return BodyMetricUseCase(session=session, user_repo=user_repo, body_metric_service=body_metric_service)


BodyMetricUseCaseDep = Annotated[BodyMetricUseCase, Depends(get_body_metric_use_case)]


def get_weight_trend_use_case(
    user_repo: UserRepoDep,
    body_metric_repo: BodyMetricRepoDep,
) -> GetWeightTrendUseCase:
    return GetWeightTrendUseCase(user_repo=user_repo, body_metric_repo=body_metric_repo)


GetWeightTrendUseCaseDep = Annotated[GetWeightTrendUseCase, Depends(get_weight_trend_use_case)]


def get_social_login_use_case(  # noqa: PLR0913
    session: DBSessionDep,
    user_repo: UserRepoDep,
    social_repo: UserSocialAccountRepoDep,
    user_provisioning: UserProvisioningServiceDep,
    auth_service: AuthServiceDep,
    google_service: GoogleOAuthServiceDep,
) -> SocialLoginUseCase:
    return SocialLoginUseCase(
        session=session,
        user_repo=user_repo,
        social_repo=social_repo,
        user_provisioning=user_provisioning,
        auth_service=auth_service,
        google_service=google_service,
    )


SocialLoginUseCaseDep = Annotated[SocialLoginUseCase, Depends(get_social_login_use_case)]


def get_complete_registration_use_case(
    session: DBSessionDep,
    user_repo: UserRepoDep,
    user_provisioning: UserProvisioningServiceDep,
    redis: RedisDep,
) -> CompleteRegistrationUseCase:
    return CompleteRegistrationUseCase(
        session=session,
        user_repo=user_repo,
        user_provisioning=user_provisioning,
        pending_store=PendingRegistrationStore(redis),
    )


CompleteRegistrationUseCaseDep = Annotated[CompleteRegistrationUseCase, Depends(get_complete_registration_use_case)]


# ==========================================
#  記帳 (Finance)
# ==========================================


def get_finance_dashboard_use_case(
    account_service: FinanceAccountServiceDep,
    budget_service: FinanceBudgetServiceDep,
    transaction_repo: FinanceTransactionRepoDep,
    goal_service: FinanceGoalServiceDep,
) -> GetFinanceDashboardUseCase:
    return GetFinanceDashboardUseCase(
        account_service=account_service,
        budget_service=budget_service,
        transaction_repo=transaction_repo,
        goal_service=goal_service,
    )


GetFinanceDashboardUseCaseDep = Annotated[GetFinanceDashboardUseCase, Depends(get_finance_dashboard_use_case)]


def get_finance_report_use_case(
    transaction_repo: FinanceTransactionRepoDep,
    category_repo: FinanceCategoryRepoDep,
) -> GetFinanceReportUseCase:
    return GetFinanceReportUseCase(
        transaction_repo=transaction_repo,
        category_repo=category_repo,
    )


GetFinanceReportUseCaseDep = Annotated[GetFinanceReportUseCase, Depends(get_finance_report_use_case)]


def get_close_finance_account_use_case(
    session: DBSessionDep,
    account_service: FinanceAccountServiceDep,
    transaction_service: FinanceTransactionServiceDep,
    goal_service: FinanceGoalServiceDep,
) -> CloseFinanceAccountUseCase:
    return CloseFinanceAccountUseCase(
        session=session,
        account_service=account_service,
        transaction_service=transaction_service,
        goal_service=goal_service,
    )


CloseFinanceAccountUseCaseDep = Annotated[CloseFinanceAccountUseCase, Depends(get_close_finance_account_use_case)]


def get_partition_finance_account_use_case(
    session: DBSessionDep,
    account_service: FinanceAccountServiceDep,
    transaction_service: FinanceTransactionServiceDep,
) -> PartitionFinanceAccountUseCase:
    return PartitionFinanceAccountUseCase(
        session=session,
        account_service=account_service,
        transaction_service=transaction_service,
    )


PartitionFinanceAccountUseCaseDep = Annotated[
    PartitionFinanceAccountUseCase, Depends(get_partition_finance_account_use_case)
]


def get_admin_permission_change_use_case(
    session: DBSessionDep,
    admin_service: AdminServiceDep,
    permission_epoch_service: PermissionEpochServiceDep,
) -> AdminPermissionChangeUseCase:
    return AdminPermissionChangeUseCase(
        session=session,
        admin_service=admin_service,
        permission_epoch_service=permission_epoch_service,
    )


AdminPermissionChangeUseCaseDep = Annotated[AdminPermissionChangeUseCase, Depends(get_admin_permission_change_use_case)]


def get_update_system_module_use_case(
    session: DBSessionDep,
    admin_service: AdminServiceDep,
    module_availability_service: ModuleAvailabilityServiceDep,
) -> UpdateSystemModuleUseCase:
    return UpdateSystemModuleUseCase(
        session=session,
        admin_service=admin_service,
        module_availability_service=module_availability_service,
    )


UpdateSystemModuleUseCaseDep = Annotated[UpdateSystemModuleUseCase, Depends(get_update_system_module_use_case)]


def get_admin_file_use_case(  # noqa: PLR0913
    file_service: FileServiceDep,
    file_resource_repo: FileResourceRepoDep,
    note_attachment_repo: NoteFileAttachmentRepoDep,
    food_item_repo: FoodItemRepoDep,
    exercise_repo: ExerciseRepoDep,
    date_location_repo: DateLocationRepoDep,
    image_transform_job_repo: ImageTransformJobRepoDep,
    product_image_repo: ProductImageRepoDep,
) -> AdminFileUseCase:
    return AdminFileUseCase(
        file_service=file_service,
        file_resource_repo=file_resource_repo,
        note_attachment_repo=note_attachment_repo,
        food_item_repo=food_item_repo,
        exercise_repo=exercise_repo,
        date_location_repo=date_location_repo,
        image_transform_job_repo=image_transform_job_repo,
        product_image_repo=product_image_repo,
    )


AdminFileUseCaseDep = Annotated[AdminFileUseCase, Depends(get_admin_file_use_case)]


def get_delete_image_transform_use_case(  # noqa: PLR0913
    session: DBSessionDep,
    job_repo: ImageTransformJobRepoDep,
    file_repo: FileResourceRepoDep,
    file_service: FileServiceDep,
    note_attachment_repo: NoteFileAttachmentRepoDep,
    food_item_repo: FoodItemRepoDep,
    exercise_repo: ExerciseRepoDep,
    date_location_repo: DateLocationRepoDep,
) -> DeleteImageTransformUseCase:
    return DeleteImageTransformUseCase(
        session=session,
        job_repo=job_repo,
        file_repo=file_repo,
        file_service=file_service,
        note_attachment_repo=note_attachment_repo,
        food_item_repo=food_item_repo,
        exercise_repo=exercise_repo,
        date_location_repo=date_location_repo,
    )


DeleteImageTransformUseCaseDep = Annotated[DeleteImageTransformUseCase, Depends(get_delete_image_transform_use_case)]


def get_manage_public_food_item_image_use_case(
    session: DBSessionDep,
    food_item_repo: FoodItemRepoDep,
    file_service: FileServiceDep,
) -> ManagePublicFoodItemImageUseCase:
    return ManagePublicFoodItemImageUseCase(
        session=session,
        food_item_repo=food_item_repo,
        file_service=file_service,
    )


ManagePublicFoodItemImageUseCaseDep = Annotated[
    ManagePublicFoodItemImageUseCase,
    Depends(get_manage_public_food_item_image_use_case),
]


def get_import_food_catalog_use_case(
    session: DBSessionDep,
    food_item_repo: FoodItemRepoDep,
    food_vendor_repo: FoodVendorRepoDep,
    food_category_repo: FoodCategoryRepoDep,
) -> ImportFoodCatalogUseCase:
    return ImportFoodCatalogUseCase(
        session=session,
        food_item_repo=food_item_repo,
        food_vendor_repo=food_vendor_repo,
        food_category_repo=food_category_repo,
    )


ImportFoodCatalogUseCaseDep = Annotated[ImportFoodCatalogUseCase, Depends(get_import_food_catalog_use_case)]


def get_recommend_food_use_case(food_item_repo: FoodItemRepoDep) -> RecommendFoodUseCase:
    return RecommendFoodUseCase(food_item_repo=food_item_repo)


RecommendFoodUseCaseDep = Annotated[RecommendFoodUseCase, Depends(get_recommend_food_use_case)]


def get_manage_own_food_item_image_use_case(
    session: DBSessionDep,
    food_item_repo: FoodItemRepoDep,
    file_service: FileServiceDep,
) -> ManageOwnFoodItemImageUseCase:
    return ManageOwnFoodItemImageUseCase(
        session=session,
        food_item_repo=food_item_repo,
        file_service=file_service,
    )


ManageOwnFoodItemImageUseCaseDep = Annotated[
    ManageOwnFoodItemImageUseCase,
    Depends(get_manage_own_food_item_image_use_case),
]


def get_manage_public_exercise_image_use_case(
    session: DBSessionDep,
    exercise_repo: ExerciseRepoDep,
    file_service: FileServiceDep,
) -> ManagePublicExerciseImageUseCase:
    return ManagePublicExerciseImageUseCase(
        session=session,
        exercise_repo=exercise_repo,
        file_service=file_service,
    )


ManagePublicExerciseImageUseCaseDep = Annotated[
    ManagePublicExerciseImageUseCase,
    Depends(get_manage_public_exercise_image_use_case),
]


def get_manage_own_exercise_image_use_case(
    session: DBSessionDep,
    exercise_repo: ExerciseRepoDep,
    file_service: FileServiceDep,
) -> ManageOwnExerciseImageUseCase:
    return ManageOwnExerciseImageUseCase(
        session=session,
        exercise_repo=exercise_repo,
        file_service=file_service,
    )


ManageOwnExerciseImageUseCaseDep = Annotated[
    ManageOwnExerciseImageUseCase,
    Depends(get_manage_own_exercise_image_use_case),
]


def get_public_note_use_case(
    note_repo: NoteRepoDep,
    user_repo: UserRepoDep,
) -> PublicNoteUseCase:
    return PublicNoteUseCase(note_repo=note_repo, user_repo=user_repo)


PublicNoteUseCaseDep = Annotated[PublicNoteUseCase, Depends(get_public_note_use_case)]


def get_comment_use_case(  # noqa: PLR0913
    session: DBSessionDep,
    note_repo: NoteRepoDep,
    comment_repo: CommentRepoDep,
    comment_service: CommentServiceDep,
    user_repo: UserRepoDep,
    redis: RedisDep,
) -> CommentUseCase:
    return CommentUseCase(
        session=session,
        note_repo=note_repo,
        comment_repo=comment_repo,
        comment_service=comment_service,
        user_repo=user_repo,
        redis=redis,
    )


CommentUseCaseDep = Annotated[CommentUseCase, Depends(get_comment_use_case)]


def get_kick_member_use_case(
    session: DBSessionDep,
    room_service: ChatRoomServiceDep,
    user_repo: UserRepoDep,
    redis: RedisDep,
) -> KickMemberUseCase:
    return KickMemberUseCase(session=session, room_service=room_service, user_repo=user_repo, redis=redis)


KickMemberUseCaseDep = Annotated[KickMemberUseCase, Depends(get_kick_member_use_case)]


def get_notify_offline_members_use_case(
    member_repo: ChatRoomMemberRepoDep,
    room_service: ChatRoomServiceDep,
    notification_service: NotificationServiceDep,
) -> NotifyOfflineMembersUseCase:
    return NotifyOfflineMembersUseCase(
        member_repo=member_repo, room_service=room_service, notification_service=notification_service
    )


NotifyOfflineMembersUseCaseDep = Annotated[NotifyOfflineMembersUseCase, Depends(get_notify_offline_members_use_case)]


def get_finalize_date_invite_use_case(
    session: DBSessionDep,
    invite_service: DateInviteServiceDep,
) -> FinalizeDateInviteUseCase:
    return FinalizeDateInviteUseCase(session=session, invite_service=invite_service)


FinalizeDateInviteUseCaseDep = Annotated[FinalizeDateInviteUseCase, Depends(get_finalize_date_invite_use_case)]


def get_preview_invitation_use_case(
    invitation_service: CoachingInvitationServiceDep,
    user_repo: UserRepoDep,
    availability: ModuleAvailabilityServiceDep,
) -> PreviewInvitationUseCase:
    return PreviewInvitationUseCase(
        invitation_service=invitation_service, user_repo=user_repo, availability=availability
    )


PreviewInvitationUseCaseDep = Annotated[PreviewInvitationUseCase, Depends(get_preview_invitation_use_case)]


def get_accept_invitation_use_case(  # noqa: PLR0913
    session: DBSessionDep,
    invitation_service: CoachingInvitationServiceDep,
    relationship_service: CoachingRelationshipServiceDep,
    relationship_repo: CoachingRelationshipRepoDep,
    user_repo: UserRepoDep,
    availability: ModuleAvailabilityServiceDep,
) -> AcceptInvitationUseCase:
    return AcceptInvitationUseCase(
        session=session,
        invitation_service=invitation_service,
        relationship_service=relationship_service,
        relationship_repo=relationship_repo,
        user_repo=user_repo,
        availability=availability,
    )


AcceptInvitationUseCaseDep = Annotated[AcceptInvitationUseCase, Depends(get_accept_invitation_use_case)]


def get_coaching_relationship_query_use_case(
    relationship_repo: CoachingRelationshipRepoDep,
    user_repo: UserRepoDep,
) -> CoachingRelationshipQueryUseCase:
    return CoachingRelationshipQueryUseCase(relationship_repo=relationship_repo, user_repo=user_repo)


CoachingRelationshipQueryUseCaseDep = Annotated[
    CoachingRelationshipQueryUseCase, Depends(get_coaching_relationship_query_use_case)
]


def get_trainee_workout_log_use_case(
    relationship_repo: CoachingRelationshipRepoDep,
    workout_session_repo: WorkoutSessionRepoDep,
    user_repo: UserRepoDep,
) -> TraineeWorkoutLogUseCase:
    return TraineeWorkoutLogUseCase(
        relationship_repo=relationship_repo,
        workout_session_repo=workout_session_repo,
        user_repo=user_repo,
    )


TraineeWorkoutLogUseCaseDep = Annotated[TraineeWorkoutLogUseCase, Depends(get_trainee_workout_log_use_case)]


def get_training_template_write_use_case(
    session: DBSessionDep,
    template_service: TrainingTemplateServiceDep,
    exercise_repo: ExerciseRepoDep,
) -> TrainingTemplateWriteUseCase:
    return TrainingTemplateWriteUseCase(session=session, template_service=template_service, exercise_repo=exercise_repo)


TrainingTemplateWriteUseCaseDep = Annotated[TrainingTemplateWriteUseCase, Depends(get_training_template_write_use_case)]


def get_training_program_write_use_case(
    session: DBSessionDep,
    program_service: TrainingProgramServiceDep,
    template_repo: TrainingTemplateRepoDep,
    exercise_repo: ExerciseRepoDep,
) -> TrainingProgramWriteUseCase:
    return TrainingProgramWriteUseCase(
        session=session,
        program_service=program_service,
        template_repo=template_repo,
        exercise_repo=exercise_repo,
    )


TrainingProgramWriteUseCaseDep = Annotated[TrainingProgramWriteUseCase, Depends(get_training_program_write_use_case)]


def get_training_override_write_use_case(  # noqa: PLR0913
    session: DBSessionDep,
    override_service: TrainingOverrideServiceDep,
    template_repo: TrainingTemplateRepoDep,
    program_repo: TrainingProgramRepoDep,
    relationship_repo: CoachingRelationshipRepoDep,
    exercise_repo: ExerciseRepoDep,
) -> TrainingOverrideWriteUseCase:
    return TrainingOverrideWriteUseCase(
        session=session,
        override_service=override_service,
        template_repo=template_repo,
        program_repo=program_repo,
        relationship_repo=relationship_repo,
        exercise_repo=exercise_repo,
    )


TrainingOverrideWriteUseCaseDep = Annotated[TrainingOverrideWriteUseCase, Depends(get_training_override_write_use_case)]


def get_training_content_query_use_case(  # noqa: PLR0913
    template_repo: TrainingTemplateRepoDep,
    program_repo: TrainingProgramRepoDep,
    override_repo: TrainingOverrideRepoDep,
    relationship_repo: CoachingRelationshipRepoDep,
    exercise_repo: ExerciseRepoDep,
) -> TrainingContentQueryUseCase:
    return TrainingContentQueryUseCase(
        template_repo=template_repo,
        program_repo=program_repo,
        override_repo=override_repo,
        relationship_repo=relationship_repo,
        exercise_repo=exercise_repo,
    )


TrainingContentQueryUseCaseDep = Annotated[TrainingContentQueryUseCase, Depends(get_training_content_query_use_case)]


def get_my_training_use_case(  # noqa: PLR0913
    relationship_repo: CoachingRelationshipRepoDep,
    program_repo: TrainingProgramRepoDep,
    override_repo: TrainingOverrideRepoDep,
    exercise_repo: ExerciseRepoDep,
    user_repo: UserRepoDep,
) -> GetMyTrainingUseCase:
    return GetMyTrainingUseCase(
        relationship_repo=relationship_repo,
        program_repo=program_repo,
        override_repo=override_repo,
        exercise_repo=exercise_repo,
        user_repo=user_repo,
    )


GetMyTrainingUseCaseDep = Annotated[GetMyTrainingUseCase, Depends(get_my_training_use_case)]


def get_workout_draft_use_case(
    relationship_repo: CoachingRelationshipRepoDep,
    program_repo: TrainingProgramRepoDep,
    override_repo: TrainingOverrideRepoDep,
    exercise_repo: ExerciseRepoDep,
) -> GetWorkoutDraftUseCase:
    return GetWorkoutDraftUseCase(
        relationship_repo=relationship_repo,
        program_repo=program_repo,
        override_repo=override_repo,
        exercise_repo=exercise_repo,
    )


GetWorkoutDraftUseCaseDep = Annotated[GetWorkoutDraftUseCase, Depends(get_workout_draft_use_case)]


def get_checkout_use_case(
    session: DBSessionDep,
    variants: ProductVariantRepoDep,
    methods: ShippingMethodRepoDep,
    addresses: ShippingAddressRepoDep,
    orders: OrderRepoDep,
) -> CheckoutUseCase:
    return CheckoutUseCase(session, variants, methods, addresses, orders)


CheckoutUseCaseDep = Annotated[CheckoutUseCase, Depends(get_checkout_use_case)]
