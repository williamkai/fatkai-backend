"""Finance request schema專用Decimal capacity aliases。"""

from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

from app.features.finance.constants import FINANCE_AMOUNT_MAX, FINANCE_AMOUNT_MAX_DIGITS, FINANCE_AMOUNT_PLACES
from app.features.finance.utils.numeric import finance_amount_fits, normalize_finance_amount
from app.shared.numeric import ApiDecimal


def _normalize_and_validate_finance_amount(value: Decimal) -> Decimal:
    normalized = normalize_finance_amount(value)
    if not finance_amount_fits(normalized):
        raise ValueError("金額超出可儲存範圍")
    return normalized


FinanceAmount = Annotated[
    ApiDecimal,
    AfterValidator(_normalize_and_validate_finance_amount),
    Field(
        ge=-FINANCE_AMOUNT_MAX,
        le=FINANCE_AMOUNT_MAX,
        max_digits=FINANCE_AMOUNT_MAX_DIGITS,
        decimal_places=FINANCE_AMOUNT_PLACES,
    ),
]
