"""restaurant 每份營養素的輸入驗證：超過欄位小數位時先 ROUND_HALF_UP，再檢查範圍。

上限只在 API 檢查（DB 只有 >= 0 的 CHECK），日後放寬不需 migration；前端在自己的 constants 另存一份（issue #16）。
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field

from app.shared.numeric import ApiDecimal, normalize_decimal_places


def _round_to(places: int) -> Callable[[Decimal], Decimal]:
    def _validator(value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("數值必須為有限數字")
        return normalize_decimal_places(value, places)

    return _validator


# 小數位對齊 restaurant_menu_items：calories Numeric(10,1)、三大營養素 Numeric(10,2)、sodium Numeric(10,0)
MenuCaloriesDecimal = Annotated[ApiDecimal, AfterValidator(_round_to(1)), Field(ge=0, le=Decimal("9999.9"))]
MenuMacroDecimal = Annotated[ApiDecimal, AfterValidator(_round_to(2)), Field(ge=0, le=Decimal("999.99"))]
MenuSodiumDecimal = Annotated[ApiDecimal, AfterValidator(_round_to(0)), Field(ge=0, le=Decimal("99999"))]
