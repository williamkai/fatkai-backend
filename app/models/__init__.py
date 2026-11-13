"""
Alembic Migration 的 Model 匯入入口。

Alembic env.py 執行 `import app.models` 時，
會觸發此處的所有 import，確保 Base.metadata 能掃描到全部 Table。

⚠️  Model 本體定義在各 features/ 下，此處僅做匯聚，請勿在其他地方引用此包。
"""

from app.features.chat.models import ChatMessage, ChatRoom, ChatRoomMember
from app.features.coaching.models import (
    CoachingInvitation,
    CoachingRelationship,
    TrainingOverride,
    TrainingOverrideSet,
    TrainingProgram,
    TrainingProgramDay,
    TrainingProgramDaySet,
    TrainingTemplate,
    TrainingTemplateSet,
)
from app.features.date_invite.models import (
    DateInvite,
    DateInviteGuest,
    DateInviteLocation,
    DateInviteResponse,
    DateLocation,
)
from app.features.file.models import FileResource
from app.features.finance.models import (
    FinanceAccount,
    FinanceBudget,
    FinanceBudgetItem,
    FinanceCategory,
    FinanceCreditCardSettings,
    FinanceGoal,
    FinanceTransaction,
)
from app.features.fitness.models import Exercise, WorkoutSession, WorkoutSet
from app.features.health.models import BodyMetricLog
from app.features.image_transform.models import ImageTransformJob, ImageTransformStyle
from app.features.life_calculator.models import LifeCalculatorPerson, LifeGoal
from app.features.note.models import Comment, Note, NoteFileAttachment
from app.features.notification.models import PushSubscription
from app.features.nutrition.models import (
    DietLog,
    FoodCategory,
    FoodItem,
    FoodVendor,
    FoodVendorItem,
    RecommendationBlocklistEntry,
)
from app.features.shop.models import (
    Order,
    OrderLine,
    Payment,
    Product,
    ProductCategory,
    ProductImage,
    ProductVariant,
    ShippingAddress,
    ShippingMethod,
)
from app.features.user.models import SystemModule, User, UserModuleAccess, UserProfile, UserRole, UserSocialAccount

__all__ = [
    "User",
    "UserRole",
    "UserProfile",
    "UserModuleAccess",
    "SystemModule",
    "FinanceAccount",
    "FinanceBudget",
    "FinanceBudgetItem",
    "FinanceCategory",
    "FinanceCreditCardSettings",
    "FinanceGoal",
    "FinanceTransaction",
    "FoodCategory",
    "FoodItem",
    "FoodVendor",
    "FoodVendorItem",
    "RecommendationBlocklistEntry",
    "DietLog",
    "Exercise",
    "WorkoutSession",
    "WorkoutSet",
    "Note",
    "NoteFileAttachment",
    "Comment",
    "FileResource",
    "BodyMetricLog",
    "LifeCalculatorPerson",
    "LifeGoal",
    "UserSocialAccount",
    "ChatRoom",
    "ChatRoomMember",
    "ChatMessage",
    "PushSubscription",
    "DateLocation",
    "DateInvite",
    "DateInviteLocation",
    "DateInviteGuest",
    "DateInviteResponse",
    "ImageTransformJob",
    "ImageTransformStyle",
    "CoachingInvitation",
    "CoachingRelationship",
    "TrainingTemplate",
    "TrainingTemplateSet",
    "TrainingProgram",
    "TrainingProgramDay",
    "TrainingProgramDaySet",
    "TrainingOverride",
    "TrainingOverrideSet",
    "Order",
    "OrderLine",
    "Payment",
    "Product",
    "ProductCategory",
    "ProductImage",
    "ProductVariant",
    "ShippingAddress",
    "ShippingMethod",
]
