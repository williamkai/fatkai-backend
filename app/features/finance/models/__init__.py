"""記帳 ORM 模型匯總。

關係概要：User 擁有多個 Account / Category / Transaction / Budget / Goal。
Transaction 為核心事實表，連 account、可選 category、transfer_account、goal。
Account.current_balance 與 Goal.current_amount 為快取，由 FinanceTransactionService 維護。
"""

from .finance_account import FinanceAccount
from .finance_budget import FinanceBudget
from .finance_budget_item import FinanceBudgetItem
from .finance_category import FinanceCategory
from .finance_credit_card_settings import FinanceCreditCardSettings
from .finance_goal import FinanceGoal
from .finance_transaction import FinanceTransaction

__all__ = [
    "FinanceAccount",
    "FinanceBudget",
    "FinanceBudgetItem",
    "FinanceCategory",
    "FinanceCreditCardSettings",
    "FinanceGoal",
    "FinanceTransaction",
]
