from app.features.finance.utils.options import build_finance_options
from app.use_cases.options.schemas import AppOptionsRead


class GetAppOptionsUseCase:
    """彙總各 feature 靜態選項（無 DB）"""

    def execute(self) -> AppOptionsRead:
        return AppOptionsRead(finance=build_finance_options())
