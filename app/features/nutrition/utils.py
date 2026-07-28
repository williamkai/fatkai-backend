from decimal import Decimal

from app.features.nutrition.constants import PLACES_CALORIES, PLACES_MACROS, PLACES_SERVING, PLACES_SODIUM
from app.shared.numeric import decimal_round, to_decimal


def nutrition_numeric_fits(value: Decimal, maximum: Decimal) -> bool:
    """檢查 Decimal 是否為 finite 且可由對應 Nutrition Numeric 欄位表示。"""
    return value.is_finite() and abs(value) <= maximum


def round_logged_nutrients(raw: dict[str, Decimal]) -> dict[str, Decimal]:
    """依營養素語意 round 後的 logged_* 快照。"""
    return {
        "logged_calories": decimal_round(to_decimal(raw["logged_calories"]), PLACES_CALORIES),
        "logged_protein": decimal_round(to_decimal(raw["logged_protein"]), PLACES_MACROS),
        "logged_fat": decimal_round(to_decimal(raw["logged_fat"]), PLACES_MACROS),
        "logged_carbs": decimal_round(to_decimal(raw["logged_carbs"]), PLACES_MACROS),
        "logged_sodium": decimal_round(to_decimal(raw["logged_sodium"]), PLACES_SODIUM),
    }


def normalize_food_nutrients(data: dict[str, object]) -> None:
    """就地正規化食物營養素欄位（建立 / 更新前呼叫）。"""
    decimal_fields: dict[str, int] = {
        "serving_amount": PLACES_SERVING,
        "total_servings": PLACES_SERVING,
        "calories": PLACES_CALORIES,
        "protein": PLACES_MACROS,
        "fat": PLACES_MACROS,
        "carbohydrates": PLACES_MACROS,
        "saturated_fat": PLACES_MACROS,
        "trans_fat": PLACES_MACROS,
        "sugar": PLACES_MACROS,
        "fiber": PLACES_MACROS,
        "sodium": PLACES_SODIUM,
    }
    for field, places in decimal_fields.items():
        if field in data and data[field] is not None:
            data[field] = decimal_round(to_decimal(data[field]), places)
