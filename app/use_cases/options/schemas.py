from app.features.finance.schemas.options_schema import FinanceOptionsRead
from app.features.notification.schemas.options_schema import NotificationOptionsRead
from app.features.nutrition.schemas.options_schema import NutritionOptionsRead
from app.shared.base_schema import AutoSchema


class AppOptionsRead(AutoSchema):
    """全站靜態選項彙總（各 feature 的 options 子集）"""

    finance: FinanceOptionsRead
    notification: NotificationOptionsRead
    nutrition: NutritionOptionsRead
