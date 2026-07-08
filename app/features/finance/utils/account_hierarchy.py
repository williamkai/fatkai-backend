"""帳戶父子階層純函式（無 DB）。"""

from collections.abc import Sequence
from decimal import Decimal

from app.features.finance.models import FinanceAccount


def sum_children_balance(children: Sequence[FinanceAccount]) -> Decimal:
    """子帳 current_balance 加總。"""
    return sum((child.current_balance for child in children), Decimal("0"))


def compute_family_balance(account: FinanceAccount, children: Sequence[FinanceAccount]) -> Decimal:
    """本戶總額 = 父帳自有餘額 + 子帳加總。"""
    return account.current_balance + sum_children_balance(children)
