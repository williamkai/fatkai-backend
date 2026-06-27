from app.shared.base_schema import AutoSchema


class FinanceOptionsRead(AutoSchema):
    """記帳模組靜態選項（對應 shared.constants 中的 Finance StrEnum）"""

    account_types: list[str]
    account_natures: list[str]
    category_types: list[str]
    transaction_types: list[str]
    budget_period_types: list[str]
    goal_statuses: list[str]
