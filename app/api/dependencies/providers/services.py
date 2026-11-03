from typing import Annotated

from fastapi import Depends

from app.features.auth.services import (
    AuthService,
    EmailVerificationService,
    GoogleOAuthService,
    PermissionEpochService,
    ResendEmailSender,
    TokenService,
    UserProvisioningService,
)
from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.auth.services.turnstile_service import TurnstileService
from app.features.chat.services import ChatMessageService, ChatRoomService
from app.features.coaching.services import (
    CoachingInvitationService,
    CoachingRelationshipService,
    TrainingOverrideService,
    TrainingProgramService,
    TrainingTemplateService,
)
from app.features.date_invite.services import DateInviteGuestService, DateInviteService, DateLocationService
from app.features.file.services import FileService
from app.features.finance.services import (
    FinanceAccountService,
    FinanceBudgetService,
    FinanceCategoryService,
    FinanceGoalService,
    FinanceTransactionService,
)
from app.features.fitness.services import ExerciseService, WorkoutService
from app.features.health.services import BodyMetricService
from app.features.image_transform.services import ImageTransformService, ImageTransformStyleService
from app.features.life_calculator.services import LifeCalculatorPersonService, LifeGoalService
from app.features.note.services import CommentService, NoteService
from app.features.notification.services import NotificationService
from app.features.nutrition.services import (
    DietLogService,
    FoodCategoryService,
    FoodItemService,
    FoodVendorService,
    RecommendationBlocklistService,
)
from app.features.restaurant.services import (
    CartService,
    CustomerMenuService,
    MealSessionItemService,
    MealSessionService,
    MenuItemService,
    RestaurantSettingsService,
)
from app.features.user.services import AdminService, ModuleAvailabilityService, UserService

from .core import DBSessionDep, RedisDep
from .repos import (
    BodyMetricRepoDep,
    CartRepoDep,
    ChatMessageRepoDep,
    ChatRoomMemberRepoDep,
    ChatRoomRepoDep,
    CoachingInvitationRepoDep,
    CoachingRelationshipRepoDep,
    CommentRepoDep,
    DateInviteGuestRepoDep,
    DateInviteLocationRepoDep,
    DateInviteRepoDep,
    DateInviteResponseRepoDep,
    DateLocationRepoDep,
    DietLogRepoDep,
    ExerciseRepoDep,
    FileResourceRepoDep,
    FinanceAccountRepoDep,
    FinanceBudgetRepoDep,
    FinanceCategoryRepoDep,
    FinanceCreditCardSettingsRepoDep,
    FinanceGoalRepoDep,
    FinanceTransactionRepoDep,
    FoodCategoryRepoDep,
    FoodItemRepoDep,
    FoodVendorRepoDep,
    ImageTransformJobRepoDep,
    ImageTransformStyleRepoDep,
    LifeCalculatorPersonRepoDep,
    LifeGoalRepoDep,
    MealSessionItemRepoDep,
    MealSessionRepoDep,
    MenuItemRepoDep,
    NoteFileAttachmentRepoDep,
    NoteRepoDep,
    PushSubscriptionRepoDep,
    RecommendationBlocklistRepoDep,
    RestaurantSettingsRepoDep,
    RoleRepoDep,
    SystemModuleRepoDep,
    TrainingOverrideRepoDep,
    TrainingProgramRepoDep,
    TrainingTemplateRepoDep,
    UserModuleAccessRepoDep,
    UserRepoDep,
    UserSocialAccountRepoDep,
    WorkoutSessionRepoDep,
    WorkoutSetRepoDep,
)

# ==========================================
#  基礎設施 (Infrastructure & Core)
# ==========================================

TokenServiceDep = Annotated[TokenService, Depends(TokenService)]
EmailSenderDep = Annotated[ResendEmailSender, Depends(ResendEmailSender)]
TurnstileServiceDep = Annotated[TurnstileService, Depends(TurnstileService)]


# ==========================================
#  系統與會員 (User, Auth & Admin)
# ==========================================


def get_permission_epoch_service(
    user_repo: UserRepoDep,
    redis: RedisDep,
) -> PermissionEpochService:
    return PermissionEpochService(user_repo=user_repo, redis=redis)


PermissionEpochServiceDep = Annotated[PermissionEpochService, Depends(get_permission_epoch_service)]


def get_auth_service(
    session: DBSessionDep,
    user_repo: UserRepoDep,
    token_service: TokenServiceDep,
    redis: RedisDep,
    permission_epoch_service: PermissionEpochServiceDep,
) -> AuthService:
    return AuthService(
        session=session,
        user_repo=user_repo,
        token_service=token_service,
        redis=redis,
        permission_epoch_service=permission_epoch_service,
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_user_service(
    session: DBSessionDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
    system_module_repo: SystemModuleRepoDep,
    user_module_access_repo: UserModuleAccessRepoDep,
) -> UserService:
    return UserService(
        session=session,
        user_repo=user_repo,
        role_repo=role_repo,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
    )


UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_admin_service(
    session: DBSessionDep,
    system_module_repo: SystemModuleRepoDep,
    user_module_access_repo: UserModuleAccessRepoDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
) -> AdminService:
    return AdminService(
        session=session,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
        user_repo=user_repo,
        role_repo=role_repo,
    )


AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]


def get_module_availability_service(redis: RedisDep) -> ModuleAvailabilityService:
    return ModuleAvailabilityService(redis=redis)


ModuleAvailabilityServiceDep = Annotated[ModuleAvailabilityService, Depends(get_module_availability_service)]


def get_user_provisioning_service(  # noqa: PLR0913
    session: DBSessionDep,
    user_repo: UserRepoDep,
    role_repo: RoleRepoDep,
    system_module_repo: SystemModuleRepoDep,
    user_module_access_repo: UserModuleAccessRepoDep,
    social_repo: UserSocialAccountRepoDep,
) -> UserProvisioningService:
    return UserProvisioningService(
        session=session,
        user_repo=user_repo,
        role_repo=role_repo,
        system_module_repo=system_module_repo,
        user_module_access_repo=user_module_access_repo,
        social_repo=social_repo,
    )


UserProvisioningServiceDep = Annotated[UserProvisioningService, Depends(get_user_provisioning_service)]


def get_email_verification_service(
    user_repo: UserRepoDep,
    redis: RedisDep,
    email_sender: EmailSenderDep,
) -> EmailVerificationService:
    return EmailVerificationService(
        user_repo=user_repo,
        pending_store=PendingRegistrationStore(redis),
        email_sender=email_sender,
    )


EmailVerificationServiceDep = Annotated[EmailVerificationService, Depends(get_email_verification_service)]


def get_google_oauth_service(redis: RedisDep) -> GoogleOAuthService:
    return GoogleOAuthService(redis=redis)


GoogleOAuthServiceDep = Annotated[GoogleOAuthService, Depends(get_google_oauth_service)]

# ==========================================
#  飲食紀錄 (Diet & Food)
# ==========================================


def get_food_item_service(
    session: DBSessionDep,
    food_item_repo: FoodItemRepoDep,
    food_vendor_repo: FoodVendorRepoDep,
    food_category_repo: FoodCategoryRepoDep,
) -> FoodItemService:
    return FoodItemService(
        session=session,
        food_item_repo=food_item_repo,
        food_vendor_repo=food_vendor_repo,
        food_category_repo=food_category_repo,
    )


FoodItemServiceDep = Annotated[FoodItemService, Depends(get_food_item_service)]


def get_diet_log_service(
    session: DBSessionDep,
    diet_log_repo: DietLogRepoDep,
    food_item_repo: FoodItemRepoDep,
) -> DietLogService:
    return DietLogService(
        session=session,
        diet_log_repo=diet_log_repo,
        food_item_repo=food_item_repo,
    )


DietLogServiceDep = Annotated[DietLogService, Depends(get_diet_log_service)]


def get_food_vendor_service(session: DBSessionDep, food_vendor_repo: FoodVendorRepoDep) -> FoodVendorService:
    return FoodVendorService(session=session, food_vendor_repo=food_vendor_repo)


FoodVendorServiceDep = Annotated[FoodVendorService, Depends(get_food_vendor_service)]


def get_recommendation_blocklist_service(
    session: DBSessionDep,
    blocklist_repo: RecommendationBlocklistRepoDep,
    food_item_repo: FoodItemRepoDep,
) -> RecommendationBlocklistService:
    return RecommendationBlocklistService(session=session, blocklist_repo=blocklist_repo, food_item_repo=food_item_repo)


RecommendationBlocklistServiceDep = Annotated[
    RecommendationBlocklistService, Depends(get_recommendation_blocklist_service)
]


def get_food_category_service(session: DBSessionDep, food_category_repo: FoodCategoryRepoDep) -> FoodCategoryService:
    return FoodCategoryService(session=session, food_category_repo=food_category_repo)


FoodCategoryServiceDep = Annotated[FoodCategoryService, Depends(get_food_category_service)]


# ==========================================
#  健身訓練 (Exercise & Workout)
# ==========================================


def get_exercise_service(
    session: DBSessionDep,
    exercise_repo: ExerciseRepoDep,
) -> ExerciseService:
    return ExerciseService(session=session, exercise_repo=exercise_repo)


ExerciseServiceDep = Annotated[ExerciseService, Depends(get_exercise_service)]


def get_workout_service(
    session: DBSessionDep,
    workout_session_repo: WorkoutSessionRepoDep,
    workout_set_repo: WorkoutSetRepoDep,
    exercise_repo: ExerciseRepoDep,
) -> WorkoutService:
    return WorkoutService(
        session=session,
        workout_session_repo=workout_session_repo,
        workout_set_repo=workout_set_repo,
        exercise_repo=exercise_repo,
    )


WorkoutServiceDep = Annotated[WorkoutService, Depends(get_workout_service)]


# ==========================================
#  體態紀錄 (Body Metric)
# ==========================================


def get_body_metric_service(
    session: DBSessionDep,
    body_metric_repo: BodyMetricRepoDep,
) -> BodyMetricService:
    return BodyMetricService(session=session, body_metric_repo=body_metric_repo)


BodyMetricServiceDep = Annotated[BodyMetricService, Depends(get_body_metric_service)]


# ==========================================
#  人生計算器 (Life Calculator)
# ==========================================


def get_life_calculator_person_service(
    session: DBSessionDep,
    person_repo: LifeCalculatorPersonRepoDep,
    goal_repo: LifeGoalRepoDep,
) -> LifeCalculatorPersonService:
    return LifeCalculatorPersonService(session=session, person_repo=person_repo, goal_repo=goal_repo)


LifeCalculatorPersonServiceDep = Annotated[LifeCalculatorPersonService, Depends(get_life_calculator_person_service)]


def get_life_goal_service(
    session: DBSessionDep,
    goal_repo: LifeGoalRepoDep,
    person_repo: LifeCalculatorPersonRepoDep,
) -> LifeGoalService:
    return LifeGoalService(session=session, goal_repo=goal_repo, person_repo=person_repo)


LifeGoalServiceDep = Annotated[LifeGoalService, Depends(get_life_goal_service)]


# ==========================================
#  檔案與筆記 (File & Note)
# ==========================================


def get_file_service(
    session: DBSessionDep,
    file_resource_repo: FileResourceRepoDep,
) -> FileService:
    return FileService(session=session, file_resource_repo=file_resource_repo)


FileServiceDep = Annotated[FileService, Depends(get_file_service)]


def get_note_service(
    session: DBSessionDep,
    note_repo: NoteRepoDep,
    note_file_attachment_repo: NoteFileAttachmentRepoDep,
    file_service: FileServiceDep,
    redis: RedisDep,
) -> NoteService:
    return NoteService(
        session=session,
        note_repo=note_repo,
        note_file_attachment_repo=note_file_attachment_repo,
        file_service=file_service,
        redis=redis,
    )


NoteServiceDep = Annotated[NoteService, Depends(get_note_service)]


def get_comment_service(
    session: DBSessionDep,
    comment_repo: CommentRepoDep,
    note_repo: NoteRepoDep,
    redis: RedisDep,
) -> CommentService:
    return CommentService(session=session, comment_repo=comment_repo, note_repo=note_repo, redis=redis)


CommentServiceDep = Annotated[CommentService, Depends(get_comment_service)]


# ==========================================
#  記帳 (Finance)
# ==========================================


def get_finance_account_service(
    session: DBSessionDep,
    account_repo: FinanceAccountRepoDep,
    cc_settings_repo: FinanceCreditCardSettingsRepoDep,
    goal_repo: FinanceGoalRepoDep,
) -> FinanceAccountService:
    return FinanceAccountService(
        session=session,
        account_repo=account_repo,
        cc_settings_repo=cc_settings_repo,
        goal_repo=goal_repo,
    )


FinanceAccountServiceDep = Annotated[FinanceAccountService, Depends(get_finance_account_service)]


def get_finance_category_service(
    session: DBSessionDep,
    category_repo: FinanceCategoryRepoDep,
) -> FinanceCategoryService:
    return FinanceCategoryService(session=session, category_repo=category_repo)


FinanceCategoryServiceDep = Annotated[FinanceCategoryService, Depends(get_finance_category_service)]


def get_finance_transaction_service(
    session: DBSessionDep,
    transaction_repo: FinanceTransactionRepoDep,
    account_repo: FinanceAccountRepoDep,
    category_repo: FinanceCategoryRepoDep,
    goal_repo: FinanceGoalRepoDep,
) -> FinanceTransactionService:
    return FinanceTransactionService(
        session=session,
        transaction_repo=transaction_repo,
        account_repo=account_repo,
        category_repo=category_repo,
        goal_repo=goal_repo,
    )


FinanceTransactionServiceDep = Annotated[FinanceTransactionService, Depends(get_finance_transaction_service)]


def get_finance_budget_service(
    session: DBSessionDep,
    budget_repo: FinanceBudgetRepoDep,
    category_repo: FinanceCategoryRepoDep,
    transaction_repo: FinanceTransactionRepoDep,
) -> FinanceBudgetService:
    return FinanceBudgetService(
        session=session,
        budget_repo=budget_repo,
        category_repo=category_repo,
        transaction_repo=transaction_repo,
    )


FinanceBudgetServiceDep = Annotated[FinanceBudgetService, Depends(get_finance_budget_service)]


def get_finance_goal_service(
    session: DBSessionDep,
    goal_repo: FinanceGoalRepoDep,
    account_repo: FinanceAccountRepoDep,
) -> FinanceGoalService:
    return FinanceGoalService(
        session=session,
        goal_repo=goal_repo,
        account_repo=account_repo,
    )


FinanceGoalServiceDep = Annotated[FinanceGoalService, Depends(get_finance_goal_service)]


# ==========================================
#  聊天室 (Chat)
# ==========================================


def get_chat_room_service(
    session: DBSessionDep,
    room_repo: ChatRoomRepoDep,
    member_repo: ChatRoomMemberRepoDep,
    redis: RedisDep,
) -> ChatRoomService:
    return ChatRoomService(session=session, room_repo=room_repo, member_repo=member_repo, redis=redis)


ChatRoomServiceDep = Annotated[ChatRoomService, Depends(get_chat_room_service)]


def get_chat_message_service(
    session: DBSessionDep,
    message_repo: ChatMessageRepoDep,
    member_repo: ChatRoomMemberRepoDep,
    room_repo: ChatRoomRepoDep,
    redis: RedisDep,
) -> ChatMessageService:
    return ChatMessageService(
        session=session,
        message_repo=message_repo,
        member_repo=member_repo,
        room_repo=room_repo,
        redis=redis,
    )


ChatMessageServiceDep = Annotated[ChatMessageService, Depends(get_chat_message_service)]


# ==========================================
#  推播通知 (Notification)
# ==========================================


def get_notification_service(
    session: DBSessionDep,
    subscription_repo: PushSubscriptionRepoDep,
) -> NotificationService:
    return NotificationService(session=session, subscription_repo=subscription_repo)


NotificationServiceDep = Annotated[NotificationService, Depends(get_notification_service)]


# ==========================================
#  約會邀請 (Date Invite)
# ==========================================


def get_date_location_service(
    session: DBSessionDep,
    location_repo: DateLocationRepoDep,
    file_service: FileServiceDep,
) -> DateLocationService:
    return DateLocationService(session=session, location_repo=location_repo, file_service=file_service)


DateLocationServiceDep = Annotated[DateLocationService, Depends(get_date_location_service)]


def get_coaching_invitation_service(
    session: DBSessionDep,
    invitation_repo: CoachingInvitationRepoDep,
) -> CoachingInvitationService:
    return CoachingInvitationService(session=session, invitation_repo=invitation_repo)


CoachingInvitationServiceDep = Annotated[CoachingInvitationService, Depends(get_coaching_invitation_service)]


def get_coaching_relationship_service(
    session: DBSessionDep,
    relationship_repo: CoachingRelationshipRepoDep,
) -> CoachingRelationshipService:
    return CoachingRelationshipService(session=session, relationship_repo=relationship_repo)


CoachingRelationshipServiceDep = Annotated[CoachingRelationshipService, Depends(get_coaching_relationship_service)]


def get_training_template_service(
    session: DBSessionDep,
    template_repo: TrainingTemplateRepoDep,
) -> TrainingTemplateService:
    return TrainingTemplateService(session=session, template_repo=template_repo)


TrainingTemplateServiceDep = Annotated[TrainingTemplateService, Depends(get_training_template_service)]


def get_training_program_service(
    session: DBSessionDep,
    program_repo: TrainingProgramRepoDep,
    relationship_repo: CoachingRelationshipRepoDep,
) -> TrainingProgramService:
    return TrainingProgramService(session=session, program_repo=program_repo, relationship_repo=relationship_repo)


TrainingProgramServiceDep = Annotated[TrainingProgramService, Depends(get_training_program_service)]


def get_training_override_service(
    session: DBSessionDep,
    override_repo: TrainingOverrideRepoDep,
    relationship_repo: CoachingRelationshipRepoDep,
) -> TrainingOverrideService:
    return TrainingOverrideService(session=session, override_repo=override_repo, relationship_repo=relationship_repo)


TrainingOverrideServiceDep = Annotated[TrainingOverrideService, Depends(get_training_override_service)]


def get_date_invite_service(  # noqa: PLR0913
    session: DBSessionDep,
    invite_repo: DateInviteRepoDep,
    invite_location_repo: DateInviteLocationRepoDep,
    location_repo: DateLocationRepoDep,
    guest_repo: DateInviteGuestRepoDep,
    response_repo: DateInviteResponseRepoDep,
) -> DateInviteService:
    return DateInviteService(
        session=session,
        invite_repo=invite_repo,
        invite_location_repo=invite_location_repo,
        location_repo=location_repo,
        guest_repo=guest_repo,
        response_repo=response_repo,
    )


DateInviteServiceDep = Annotated[DateInviteService, Depends(get_date_invite_service)]


def get_date_invite_guest_service(
    session: DBSessionDep,
    guest_repo: DateInviteGuestRepoDep,
    invite_location_repo: DateInviteLocationRepoDep,
    response_repo: DateInviteResponseRepoDep,
) -> DateInviteGuestService:
    return DateInviteGuestService(
        session=session,
        guest_repo=guest_repo,
        invite_location_repo=invite_location_repo,
        response_repo=response_repo,
    )


DateInviteGuestServiceDep = Annotated[DateInviteGuestService, Depends(get_date_invite_guest_service)]


def get_image_transform_service(
    session: DBSessionDep,
    job_repo: ImageTransformJobRepoDep,
    style_repo: ImageTransformStyleRepoDep,
    file_service: FileServiceDep,
    redis: RedisDep,
) -> ImageTransformService:
    return ImageTransformService(
        session=session, job_repo=job_repo, style_repo=style_repo, file_service=file_service, redis=redis
    )


ImageTransformServiceDep = Annotated[ImageTransformService, Depends(get_image_transform_service)]


def get_image_transform_style_service(
    session: DBSessionDep,
    style_repo: ImageTransformStyleRepoDep,
    redis: RedisDep,
) -> ImageTransformStyleService:
    return ImageTransformStyleService(session=session, style_repo=style_repo, redis=redis)


ImageTransformStyleServiceDep = Annotated[ImageTransformStyleService, Depends(get_image_transform_style_service)]


# ==========================================
#  餐廳點餐 (Restaurant)
# ==========================================


def get_menu_item_service(
    session: DBSessionDep, menu_item_repo: MenuItemRepoDep, meal_session_item_repo: MealSessionItemRepoDep
) -> MenuItemService:
    return MenuItemService(
        session=session, menu_item_repo=menu_item_repo, meal_session_item_repo=meal_session_item_repo
    )


MenuItemServiceDep = Annotated[MenuItemService, Depends(get_menu_item_service)]


def get_meal_session_service(
    session: DBSessionDep,
    meal_session_repo: MealSessionRepoDep,
    meal_session_item_repo: MealSessionItemRepoDep,
    cart_repo: CartRepoDep,
) -> MealSessionService:
    return MealSessionService(
        session=session,
        meal_session_repo=meal_session_repo,
        meal_session_item_repo=meal_session_item_repo,
        cart_repo=cart_repo,
    )


MealSessionServiceDep = Annotated[MealSessionService, Depends(get_meal_session_service)]


def get_meal_session_item_service(
    session: DBSessionDep,
    meal_session_repo: MealSessionRepoDep,
    menu_item_repo: MenuItemRepoDep,
    meal_session_item_repo: MealSessionItemRepoDep,
    cart_repo: CartRepoDep,
) -> MealSessionItemService:
    return MealSessionItemService(
        session=session,
        meal_session_repo=meal_session_repo,
        menu_item_repo=menu_item_repo,
        meal_session_item_repo=meal_session_item_repo,
        cart_repo=cart_repo,
    )


MealSessionItemServiceDep = Annotated[MealSessionItemService, Depends(get_meal_session_item_service)]


def get_restaurant_settings_service(
    session: DBSessionDep, restaurant_settings_repo: RestaurantSettingsRepoDep
) -> RestaurantSettingsService:
    return RestaurantSettingsService(session=session, restaurant_settings_repo=restaurant_settings_repo)


RestaurantSettingsServiceDep = Annotated[RestaurantSettingsService, Depends(get_restaurant_settings_service)]


def get_customer_menu_service(
    meal_session_repo: MealSessionRepoDep, meal_session_item_repo: MealSessionItemRepoDep, cart_repo: CartRepoDep
) -> CustomerMenuService:
    return CustomerMenuService(
        meal_session_repo=meal_session_repo, meal_session_item_repo=meal_session_item_repo, cart_repo=cart_repo
    )


CustomerMenuServiceDep = Annotated[CustomerMenuService, Depends(get_customer_menu_service)]


def get_cart_service(
    session: DBSessionDep,
    cart_repo: CartRepoDep,
    meal_session_repo: MealSessionRepoDep,
    meal_session_item_repo: MealSessionItemRepoDep,
    restaurant_settings_repo: RestaurantSettingsRepoDep,
) -> CartService:
    return CartService(session, cart_repo, meal_session_repo, meal_session_item_repo, restaurant_settings_repo)


CartServiceDep = Annotated[CartService, Depends(get_cart_service)]
