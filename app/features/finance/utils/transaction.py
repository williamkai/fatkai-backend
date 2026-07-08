"""交易相關純函式（無 DB）。"""

from app.shared.constants import FinanceCategoryType, FinanceTransactionType


def expected_category_type_for_transaction(transaction_type: str) -> str | None:
    """income / expense 交易對應的分類類型；transfer / adjustment 不綁分類。"""
    mapping: dict[str, str] = {
        FinanceTransactionType.INCOME.value: FinanceCategoryType.INCOME.value,
        FinanceTransactionType.EXPENSE.value: FinanceCategoryType.EXPENSE.value,
    }
    return mapping.get(transaction_type)
