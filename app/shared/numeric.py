"""數值精度工具：業務數字僅用 to_decimal + decimal_round；領域複合函式與 Decimal 轉換。"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import PlainSerializer


def _decimal_to_api_number(value: Decimal) -> float:
    """JSON / OpenAPI 序列化：Decimal → float（傳輸層 number 契約）。"""
    return float(value)


ApiDecimal = Annotated[
    Decimal,
    PlainSerializer(_decimal_to_api_number, return_type=float, when_used="json"),
]


def to_decimal(value: object, default: Decimal | None = None) -> Decimal:
    """將 SQL 聚合結果或輸入值安全轉為 Decimal。

    `value` 為 None 時回傳 `default`；若 `default` 也未提供（None），靜默回退為 `Decimal("0")`。
    """
    if value is None:
        return default if default is not None else Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def decimal_round(value: Decimal, places: int = 2) -> Decimal:
    """Decimal 四捨五入至指定小數位（ROUND_HALF_UP）。"""
    quantize_str = "1" if places == 0 else "0." + "0" * (places - 1) + "1"
    return value.quantize(Decimal(quantize_str), rounding=ROUND_HALF_UP)


def normalize_decimal_places(value: Decimal, places: int) -> Decimal:
    """將輸入 round 至指定小數位（ROUND_HALF_UP）；供 schema / service 共用。"""
    return decimal_round(to_decimal(value), places)
