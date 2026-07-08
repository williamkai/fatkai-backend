from sqlalchemy.orm import noload

from app.features.finance.models import FinanceAccount, FinanceCategory, FinanceCreditCardSettings


def account_scalar_opts() -> tuple:
    """Account 僅 scalar（不含 credit_card_settings / transactions / parent tree）。"""
    return (
        noload(FinanceAccount.user),
        noload(FinanceAccount.transactions),
        noload(FinanceAccount.transfer_transactions),
        noload(FinanceAccount.credit_card_settings),
        noload(FinanceAccount.parent),
        noload(FinanceAccount.children),
    )


def category_scalar_opts() -> tuple:
    """Category 僅 scalar（不含 parent/children 樹）。"""
    return (
        noload(FinanceCategory.user),
        noload(FinanceCategory.parent),
        noload(FinanceCategory.children),
        noload(FinanceCategory.transactions),
        noload(FinanceCategory.budget_items),
    )


def cc_settings_scalar_opts() -> tuple:
    """CreditCardSettings 僅 scalar（不含 account 反向 FK）。"""
    return (
        noload(FinanceCreditCardSettings.account),
        noload(FinanceCreditCardSettings.default_payment_account),
    )
