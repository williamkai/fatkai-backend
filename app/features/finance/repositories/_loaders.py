from sqlalchemy.orm import noload

from app.features.finance.models import FinanceAccount, FinanceCategory, FinanceCreditCardSettings
from app.shared.types import LoaderOptions


def account_scalar_opts() -> LoaderOptions:
    """Account 僅 scalar（不含 credit_card_settings / transactions / parent tree）。"""
    return (
        noload(FinanceAccount.user),
        noload(FinanceAccount.transactions),
        noload(FinanceAccount.transfer_transactions),
        noload(FinanceAccount.credit_card_settings),
        noload(FinanceAccount.parent),
        noload(FinanceAccount.children),
    )


def category_scalar_opts() -> LoaderOptions:
    """Category 僅 scalar（不含 parent/children 樹）。"""
    return (
        noload(FinanceCategory.user),
        noload(FinanceCategory.parent),
        noload(FinanceCategory.children),
        noload(FinanceCategory.transactions),
        noload(FinanceCategory.budget_items),
    )


def cc_settings_scalar_opts() -> LoaderOptions:
    """CreditCardSettings 僅 scalar（不含 account 反向 FK）。"""
    return (
        noload(FinanceCreditCardSettings.account),
        noload(FinanceCreditCardSettings.default_payment_account),
    )
