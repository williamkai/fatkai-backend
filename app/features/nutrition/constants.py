from decimal import Decimal

FOOD_DESCRIPTION_MAX_LENGTH = 1000

SERVING_MAX_DIGITS = 8
SERVING_MAX = Decimal("999999.99")

CALORIES_MAX_DIGITS = 10
CALORIES_MAX = Decimal("999999999.9")

MACRO_MAX_DIGITS = 10
MACRO_MAX = Decimal("99999999.99")

SODIUM_MAX_DIGITS = 10
SODIUM_MAX = Decimal("9999999999")

LOGGED_NUTRIENT_MAXIMUMS: dict[str, Decimal] = {
    "logged_calories": CALORIES_MAX,
    "logged_protein": MACRO_MAX,
    "logged_fat": MACRO_MAX,
    "logged_carbs": MACRO_MAX,
    "logged_sodium": SODIUM_MAX,
}
