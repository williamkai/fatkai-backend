from app.features.finance.utils.options import build_finance_options
from app.features.notification.utils.options import build_notification_options
from app.features.nutrition.utils import build_nutrition_options
from app.use_cases.options.schemas import AppOptionsRead


class GetAppOptionsUseCase:
    """彙總各 feature 靜態選項（無 DB）"""

    def execute(self) -> AppOptionsRead:
        return AppOptionsRead(
            finance=build_finance_options(),
            notification=build_notification_options(),
            nutrition=build_nutrition_options(),
        )
