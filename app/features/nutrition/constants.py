from decimal import Decimal

FOOD_DESCRIPTION_MAX_LENGTH = 1000

# nutrition 欄位精度（對齊 DB Numeric）
PLACES_CALORIES = 1
PLACES_MACROS = 2
PLACES_SODIUM = 0
PLACES_SERVING = 2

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

# 食物推薦請求上限（暫定，待基準腳本實測後調整；超過一律 422）
RECOMMEND_MAX_TEMPLATES = 3
RECOMMEND_MAX_SLOTS = 3
RECOMMEND_MAX_FILTER_ITEMS = 10
RECOMMEND_BUNDLE_COUNT_DEFAULT = 5
RECOMMEND_BUNDLE_COUNT_MAX = 10
RECOMMEND_POOL_SIZE_DEFAULT = 20
RECOMMEND_POOL_SIZE_MAX = 50
RECOMMEND_SEED_MAX = 2**31 - 1
RECOMMEND_BLOCKLIST_BATCH_MAX = 50  # 推薦黑名單單次批次新增／移除的食物數上限
RECOMMEND_QUANTITY_DEFAULT = 1  # 預設只買 1 包；舊客戶端行為不變
RECOMMEND_QUANTITY_MAX = 3

# 食物推薦評分與候選帶
RECOMMEND_BAND_PERCENT = 30
RECOMMEND_PROTEIN_WEIGHT = 2
RECOMMEND_MAX_FOOD_USES = 2  # 同一 Template 各組搭配間，同一食物最多出現次數（單 Slot 的 Bundle 互不相同，故至多一次）
RECOMMEND_SLOT_CANDIDATE_MAX = 40  # 多 Slot 窮舉時，每個 Slot 進入展開的候選上限；超過以 seed 抽樣縮小

# 食物推薦運算保險（暫定，待基準腳本實測後調整）
RECOMMEND_MAX_NODES = 50_000  # 每個 Template 的展開節點數上限（確定性、主要保險）；3 個 Slot × 40 候選不剪枝約 65,640
RECOMMEND_TIMEOUT_SECONDS = 5  # 整個請求引擎運算的牆鐘上限（最後防線）
