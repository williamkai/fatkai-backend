from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AccessDeniedError, DatabaseError, NotFoundError
from app.features.nutrition.constants import PLACES_CALORIES, PLACES_MACROS, PLACES_SERVING, PLACES_SODIUM
from app.features.nutrition.models import FoodItem
from app.features.nutrition.repositories import FoodItemRepository
from app.features.nutrition.schemas.options_schema import NutritionOptionItem, NutritionOptionsRead
from app.shared.constants import Allergen, VendorChannel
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


def build_nutrition_options() -> NutritionOptionsRead:
    """從常數組裝營養選項（通路類型與過敏原的代碼與中文標籤，無 DB）。"""
    return NutritionOptionsRead(
        vendor_channels=[NutritionOptionItem(value=channel.value, label=channel.label) for channel in VendorChannel],
        allergens=[NutritionOptionItem(value=allergen.value, label=allergen.label) for allergen in Allergen],
    )


def build_source_label(vendor_names: Sequence[str], brand: str | None) -> str | None:
    """統一的來源顯示文字。

    0 家：僅品牌；1 家：與品牌相同則只顯示一個，否則 `廠商｜品牌`；
    2 家：`甲、乙｜品牌`；3 家以上：`甲、乙 等N家｜品牌`；品牌為空則省略 `｜品牌`。
    """
    names = list(dict.fromkeys(name for name in vendor_names if name))
    if not names:
        return brand or None
    if len(names) == 1 and brand and brand.lower() == names[0].lower():
        return names[0]
    shown = "、".join(names[:2]) + (f" 等{len(names)}家" if len(names) > 2 else "")
    return f"{shown}｜{brand}" if brand else shown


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
        "caffeine": PLACES_MACROS,
        "sodium": PLACES_SODIUM,
    }
    for field, places in decimal_fields.items():
        if field in data and data[field] is not None:
            data[field] = decimal_round(to_decimal(data[field]), places)


async def fork_food_item(
    session: AsyncSession,
    food_item_repo: FoodItemRepository,
    food_id: int,
    user_id: int,
    *,
    client_uuid: UUID | None = None,
) -> FoodItem:
    """
    [業務邏輯] 準備使用某個食物前的處理 (Fork 機制)。
    共用邏輯：`DietLogService`（引用既有食物記錄飲食）與 `FoodItemService`（建立全新食物即分支）都靠這個函式
    確保「使用者實際在用的一定是自己的私人 fork」。

    `client_uuid` 只在呼叫端要求 fork 具備特定身分時才給（例如 `FoodItemService.create_food` 把
    使用者送出的 client_uuid 指定給新建的 fork，讓離線重送的冪等查詢能直接命中 fork）；
    預設 `None` 時沿用原本行為，隨機產生一個新的 UUID。
    """
    # 1. 取得原始食物
    original_food = await food_item_repo.get_by_id_for_update(record_id=food_id)
    if not original_food:
        raise NotFoundError(message="找不到該食物項目")
    # 2. 私人食物：非建立者拒絕（IDOR 防護）；本人的直接回傳（已 Fork 或自建）
    if not original_food.is_public:
        if original_food.creator_id != user_id:
            raise AccessDeniedError(message="您無權使用此私人食物")
        return original_food

    # 3. 邏輯判斷：檢查是否已經 Fork 過這個原始食物
    # (避免每次加入飲食紀錄都產生一個新的 Snapshot)
    existing_fork = await food_item_repo.get_forked_item_for_update(user_id, original_food.id)
    if existing_fork:
        return existing_fork

    # 4. 資料複製：只複製資料表欄位並覆寫擁有者與來源（見 _build_fork_data）
    food_data = _build_fork_data(original_food, user_id, client_uuid)

    # image_file_id 刻意隨 Public FoodItem 複製，讓新 Fork 直接共用同一個 FileResource。

    # 5. 呼叫 Repo 建立（SAVEPOINT + UNIQUE 衝突時冪等回傳既有 fork，M-11）
    try:
        async with session.begin_nested():
            fork = await food_item_repo.create(food_data)
            # 廠商關聯在建立當下複製，Fork 不隨來源之後的變動而改變（與營養素的 Fork 語意一致）
            await food_item_repo.copy_vendor_items(original_food.id, fork.id)
            return fork
    except DatabaseError as db_err:
        if isinstance(db_err.__cause__, IntegrityError):
            existing_fork = await food_item_repo.get_forked_item_for_update(user_id, original_food.id)
            if existing_fork:
                return existing_fork
        raise


def _build_fork_data(original_food: FoodItem, user_id: int, client_uuid: UUID | None) -> dict[str, object]:
    """複製 Public FoodItem 的資料表欄位成私人 fork 的建立資料。"""
    # 使用 SQLAlchemy 的 inspect 來獲取真正的資料表欄位，避免複製到 relationship 或其他屬性
    mapper = inspect(FoodItem)

    # 這些欄位絕對不能複製，必須重設或忽略
    exclude_fields = {
        "id",
        "creator_id",
        "last_editor_id",
        "parent_id",
        "is_public",
        "created_at",
        "updated_at",
        "deleted_at",
        "client_uuid",
    }

    # 開始複製：只複製存在於 Table 的欄位
    food_data: dict[str, object] = {}
    for column in mapper.columns:
        key = column.key
        if key not in exclude_fields:
            food_data[key] = getattr(original_food, key)

    # 覆蓋關鍵業務欄位
    food_data.update(
        {
            "creator_id": user_id,  # 變成我的
            "last_editor_id": user_id,  # 最後編輯者是我
            "parent_id": original_food.id,  # 標記來源 (Foreign Key)
            "is_public": False,  # 🔥 Fork 出來的必定是私有
            "client_uuid": client_uuid or uuid4(),
        }
    )
    return food_data
