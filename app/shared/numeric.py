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

# nutrition 欄位精度（對齊 DB Numeric）
PLACES_CALORIES = 1
PLACES_MACROS = 2
PLACES_SODIUM = 0
PLACES_SERVING = 2

# 模組內沿用舊私有別名，避免大範圍重構
_PLACES_CALORIES = PLACES_CALORIES
_PLACES_MACROS = PLACES_MACROS
_PLACES_SODIUM = PLACES_SODIUM
_PLACES_SERVING = PLACES_SERVING


def to_decimal(value: object, default: Decimal | None = None) -> Decimal:
    """將 SQL 聚合結果或輸入值安全轉為 Decimal。"""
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


def round_logged_nutrients(raw: dict[str, Decimal]) -> dict[str, Decimal]:
    """依營養素語意 round 後的 logged_* 快照。"""
    return {
        "logged_calories": decimal_round(to_decimal(raw["logged_calories"]), _PLACES_CALORIES),
        "logged_protein": decimal_round(to_decimal(raw["logged_protein"]), _PLACES_MACROS),
        "logged_fat": decimal_round(to_decimal(raw["logged_fat"]), _PLACES_MACROS),
        "logged_carbs": decimal_round(to_decimal(raw["logged_carbs"]), _PLACES_MACROS),
        "logged_sodium": decimal_round(to_decimal(raw["logged_sodium"]), _PLACES_SODIUM),
    }


def normalize_food_nutrients(data: dict[str, object]) -> None:
    """就地正規化食物營養素欄位（建立 / 更新前呼叫）。"""
    decimal_fields: dict[str, int] = {
        "serving_amount": _PLACES_SERVING,
        "total_servings": _PLACES_SERVING,
        "calories": _PLACES_CALORIES,
        "protein": _PLACES_MACROS,
        "fat": _PLACES_MACROS,
        "carbohydrates": _PLACES_MACROS,
        "saturated_fat": _PLACES_MACROS,
        "trans_fat": _PLACES_MACROS,
        "sugar": _PLACES_MACROS,
        "fiber": _PLACES_MACROS,
        "sodium": _PLACES_SODIUM,
    }
    for field, places in decimal_fields.items():
        if field in data and data[field] is not None:
            data[field] = decimal_round(to_decimal(data[field]), places)
