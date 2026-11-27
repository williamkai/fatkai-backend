"""
Canonical domain 常數（Enum 與跨模組數值）。

放置原則（新增時依序判斷）：
1. 會寫入 DB / 對應 Model 欄位 → 放此檔（StrEnum）
2. 被 ≥2 個 feature 或 use case 共用 → 放此檔
3. 跨層物理或業務常數（如 ACTIVITY_MULTIPLIERS）→ 放此檔
4. 僅單一 API 的 Request/Response enum → 放 use_cases/<name>/schemas 或 feature/schemas
5. 僅單一 use case 內部計算 → 放 use_cases/<name>/constants.py（不對外）

勿將「僅供某 endpoint 顯示」的 DTO enum 放進此檔，避免表現層污染全域命名空間。
"""

from decimal import Decimal
from enum import StrEnum
from typing import TypedDict

# ──────────────────────────────────────────────
#  使用者與帳號
# ──────────────────────────────────────────────


class RoleName(StrEnum):
    """系統角色名稱 (對應 user_roles.name)"""

    ADMIN = "admin"
    USER = "user"


class Permission(StrEnum):
    """角色權限代碼 (對應 user_roles.permissions 陣列元素)"""

    ALL = "all"  # 超級管理員：擁有所有權限


class Gender(StrEnum):
    """性別 (對應 user_profiles.gender)"""

    MALE = "M"
    FEMALE = "F"
    OTHER = "O"


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


# ──────────────────────────────────────────────
#  Redis Key Prefix（跨 feature 共用）
# ──────────────────────────────────────────────

# 被 auth_service（讀/寫）或 PermissionEpochService（讀/寫）使用，集中定義避免不一致
TOKEN_BLACKLIST_PREFIX = "token_blacklist:"  # noqa: S105 (Redis key prefix，非密碼)
PERMISSION_EPOCH_PREFIX = "permission_epoch:"
# Cache-Aside 回填 TTL（寬鬆於 access token 60 分鐘，減少冷 miss 查 DB）
PERMISSION_EPOCH_CACHE_TTL_SECONDS = 7200
# 全域停用中的 Module code 集合；DB SystemModule.is_active 為唯一資料來源，啟動與 Admin 更新時同步
DISABLED_MODULES_KEY = "system_modules:disabled"


# ──────────────────────────────────────────────
#  模組授權
# ──────────────────────────────────────────────


class ModuleAccessStatus(StrEnum):
    """模組申請與授權狀態 (對應 user_module_access.status)"""

    PENDING = "pending"
    ACTIVE = "active"
    REJECTED = "rejected"
    REVOKED = "revoked"


class ModuleCode(StrEnum):
    """系統模組代碼 (對應 system_modules.code，值必須與資料庫完全一致)"""

    EXERCISE_LIB = "EXERCISE_LIB"
    FOOD_LIB = "FOOD_LIB"
    BODY_METRIC = "BODY_METRIC"
    DIET_LOG = "DIET_LOG"
    WORKOUT_LOG = "WORKOUT_LOG"
    FILES = "FILES"
    NOTE = "NOTE"
    FINANCE = "FINANCE"
    CHAT = "CHAT"
    DATE_INVITE = "DATE_INVITE"
    IMAGE_TOON = "IMAGE_TOON"
    FITNESS_COACHING = "FITNESS_COACHING"
    FOOD_RECOMMENDATION = "FOOD_RECOMMENDATION"


class ModuleMeta(TypedDict):
    """模組中繼資料（供 bootstrap 初始化 system_modules 使用）"""

    name: str
    description: str


MODULE_CATALOG: dict[ModuleCode, ModuleMeta] = {
    ModuleCode.EXERCISE_LIB: {"name": "運動動作庫", "description": "管理與查詢運動動作資料"},
    ModuleCode.FOOD_LIB: {"name": "食物資料庫", "description": "管理與查詢食物營養資料"},
    ModuleCode.BODY_METRIC: {"name": "體態紀錄", "description": "記錄體重、BMI 等體態數據"},
    ModuleCode.DIET_LOG: {"name": "飲食紀錄", "description": "追蹤每日飲食與熱量攝取"},
    ModuleCode.WORKOUT_LOG: {"name": "訓練日誌", "description": "記錄健身訓練組數與重量"},
    ModuleCode.FILES: {"name": "檔案管理", "description": "上傳與管理個人檔案"},
    ModuleCode.NOTE: {"name": "個人筆記", "description": "建立與管理個人筆記"},
    ModuleCode.FINANCE: {"name": "記帳理財", "description": "記錄收支、管理預算與財務目標"},
    ModuleCode.CHAT: {
        "name": "聊天室建立",
        "description": "建立聊天室並擔任房主；瀏覽/加入既有聊天室不需要此模組",
    },
    ModuleCode.DATE_INVITE: {
        "name": "約會邀請",
        "description": "建立約會邀請任務，產生訪客連結供對方選擇時間地點",
    },
    ModuleCode.IMAGE_TOON: {
        "name": "圖片轉換",
        "description": "上傳圖片交由背景 worker 轉換為動畫風格；受限於 CPU 資源需申請核准",
    },
    ModuleCode.FITNESS_COACHING: {
        "name": "教練工具",
        "description": "擔任教練：邀請學員綁定並提供訓練指導；學員端只需登入，不需此模組",
    },
    ModuleCode.FOOD_RECOMMENDATION: {
        "name": "食物推薦",
        "description": "依營養素範圍從通路食物推薦搭配；運算成本較高，可單獨授權或全域停用",
    },
}

DEFAULT_ACTIVE_MODULES: frozenset[ModuleCode] = frozenset(
    {
        ModuleCode.EXERCISE_LIB,
        ModuleCode.FOOD_LIB,
        ModuleCode.BODY_METRIC,
        ModuleCode.DIET_LOG,
        ModuleCode.WORKOUT_LOG,
    }
)
"""新使用者建立後自動授予 ACTIVE 的模組清單，調整預設開通範圍只需改這裡。"""


# ──────────────────────────────────────────────
#  飲食紀錄
# ──────────────────────────────────────────────


class MealType(StrEnum):
    """
    餐別 (對應 diet_logs.meal_type)
    前後端統一用字串，DB 存字串，不需要任何轉換層。

    Pydantic 收到 "lunch" → 自動驗證並轉成 MealType.LUNCH
    model_dump() 輸出 "lunch"（字串）→ 直接寫進 DB，不需要額外轉換
    """

    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"

    @property
    def label(self) -> str:
        """回傳中文顯示名稱"""
        return _MEAL_TYPE_LABELS[self]


_MEAL_TYPE_LABELS: dict[MealType, str] = {
    MealType.BREAKFAST: "早餐",
    MealType.LUNCH: "午餐",
    MealType.DINNER: "晚餐",
    MealType.SNACK: "點心",
}


class VendorChannel(StrEnum):
    """食物廠商通路類型 (對應 food_vendors.channel)；新增值需部署，新增廠商不需要"""

    CONVENIENCE_STORE = "convenience_store"  # 超商
    SUPERMARKET = "supermarket"  # 超市／量販
    RESTAURANT = "restaurant"  # 餐廳／連鎖餐飲
    STREET_FOOD = "street_food"  # 小吃店／攤販／夜市
    HOME_COOKED = "home_cooked"  # 自家煮
    OTHER = "other"

    @property
    def label(self) -> str:
        """回傳中文顯示名稱"""
        return _VENDOR_CHANNEL_LABELS[self]


_VENDOR_CHANNEL_LABELS: dict[VendorChannel, str] = {
    VendorChannel.CONVENIENCE_STORE: "超商",
    VendorChannel.SUPERMARKET: "超市／量販",
    VendorChannel.RESTAURANT: "餐廳",
    VendorChannel.STREET_FOOD: "小吃／夜市",
    VendorChannel.HOME_COOKED: "自家煮",
    VendorChannel.OTHER: "其他",
}


class Allergen(StrEnum):
    """食品過敏原代碼 (對應 food_items.allergens 陣列元素)；DB 存英文代碼，不存來源中文標示"""

    MILK = "milk"
    EGG = "egg"
    GLUTEN = "gluten"
    SOY = "soy"
    SESAME = "sesame"
    NUT_SEED = "nut_seed"
    PEANUT = "peanut"
    FISH = "fish"
    CRUSTACEAN = "crustacean"
    MOLLUSC = "mollusc"
    MANGO = "mango"
    KIWI = "kiwi"
    SULFITE = "sulfite"

    @property
    def label(self) -> str:
        """回傳中文顯示名稱"""
        return _ALLERGEN_LABELS[self]


_ALLERGEN_LABELS: dict[Allergen, str] = {
    Allergen.MILK: "牛奶、羊奶及其製品",
    Allergen.EGG: "蛋類及其製品",
    Allergen.GLUTEN: "含麩質之穀物及其製品",
    Allergen.SOY: "大豆及其製品",
    Allergen.SESAME: "芝麻及其製品",
    Allergen.NUT_SEED: "堅果類、種子類及其製品",
    Allergen.PEANUT: "花生及其製品",
    Allergen.FISH: "魚類及其製品",
    Allergen.CRUSTACEAN: "甲殼類及其製品",
    Allergen.MOLLUSC: "軟體動物類及其製品",
    Allergen.MANGO: "芒果及其製品",
    Allergen.KIWI: "奇異果及其製品",
    Allergen.SULFITE: "亞硫酸鹽類（二氧化硫殘留量每公斤十毫克以上）",
}

# Aggregate 寫入陣列上限（對齊 list API per_page max=100）
DIET_LOG_BATCH_MAX_ITEMS = 100
WORKOUT_SETS_MAX_PER_SESSION = 100
FINANCE_BUDGET_ITEMS_MAX = 100
MODULE_ACCESS_BULK_GRANT_MAX_USERS = 100


# ──────────────────────────────────────────────
#  身體數據
# ──────────────────────────────────────────────


class ActivityLevel(StrEnum):
    """活動量等級 (對應 body_metric_logs.activity_level)"""

    SEDENTARY = "sedentary"  # 久坐，幾乎不運動
    LIGHT = "light"  # 輕度，每週 1-3 次
    MODERATE = "moderate"  # 中度，每週 3-5 次
    ACTIVE = "active"  # 高度，每週 6-7 次
    VERY_ACTIVE = "very_active"  # 極度，高強度訓練或體力勞動

    @property
    def label(self) -> str:
        """回傳對應的中文標籤"""
        return _ACTIVITY_LEVEL_LABELS[self]


_ACTIVITY_LEVEL_LABELS: dict[ActivityLevel, str] = {
    ActivityLevel.SEDENTARY: "久坐",
    ActivityLevel.LIGHT: "輕度",
    ActivityLevel.MODERATE: "中度",
    ActivityLevel.ACTIVE: "高度",
    ActivityLevel.VERY_ACTIVE: "極度",
}

# 對應 Mifflin-St Jeor 公式的 TDEE 乘數
ACTIVITY_MULTIPLIERS: dict[ActivityLevel, Decimal] = {
    ActivityLevel.SEDENTARY: Decimal("1.2"),
    ActivityLevel.LIGHT: Decimal("1.375"),
    ActivityLevel.MODERATE: Decimal("1.55"),
    ActivityLevel.ACTIVE: Decimal("1.725"),
    ActivityLevel.VERY_ACTIVE: Decimal("1.9"),
}

KCAL_PER_KG_FAT: int = 7700
"""脂肪質量換算常數 (kcal/kg)，綜合分析理論體重用；僅供參考。"""


# ──────────────────────────────────────────────
#  食物 / 動作搜尋
# ──────────────────────────────────────────────


class SearchScope(StrEnum):
    """搜尋範圍策略 (食物庫、動作庫共用)"""

    ALL = "all"  # 全部公開
    MINE = "mine"  # 僅限自己
    SMART = "smart"  # 混合 (先我的，再公開)
    PUBLIC = "public"  # 僅公開
    UNUSED_PUBLIC = "unused_public"  # 我尚未 Fork 也沒用過（飲食紀錄／訓練組引用）的公開項目


# ──────────────────────────────────────────────
#  筆記
# ──────────────────────────────────────────────


class NoteVisibility(StrEnum):
    """筆記可見性（對應 notes.visibility）"""

    PRIVATE = "private"  # 僅本人
    PROFILE = "profile"  # 預留：使用者主頁公開時，訪客可在其頁面看到
    PUBLIC = "public"  # 全站公開；非 Admin 申請時需先經 PENDING 審核通過
    PENDING = "pending"  # 非 Admin 申請公開，等待 Admin 審核
    REJECTED = "rejected"  # Admin 已駁回；使用者可再次將 visibility 改為 public 重新送審


# ──────────────────────────────────────────────
#  記帳
# ──────────────────────────────────────────────


class FinanceAccountType(StrEnum):
    """記帳帳戶類型 (對應 finance_accounts.account_type)"""

    CASH = "cash"  # 現金
    BANK = "bank"  # 銀行帳戶
    EWALLET = "ewallet"  # 電子錢包
    CREDIT_CARD = "credit_card"  # 信用卡
    LOAN = "loan"  # 貸款
    INVESTMENT = "investment"  # 投資帳戶
    SAVINGS = "savings"  # 儲蓄帳戶


class FinanceAccountNature(StrEnum):
    """帳戶資產性質 (對應 finance_accounts.account_nature)"""

    ASSET = "asset"  # 資產
    LIABILITY = "liability"  # 負債


class FinanceCategoryType(StrEnum):
    """收支分類類型 (對應 finance_categories.category_type)"""

    INCOME = "income"  # 收入
    EXPENSE = "expense"  # 支出


class FinanceTransactionType(StrEnum):
    """交易類型 (對應 finance_transactions.transaction_type)"""

    INCOME = "income"  # 收入
    EXPENSE = "expense"  # 支出
    TRANSFER = "transfer"  # 轉帳
    ADJUSTMENT_ADD = "adjustment_add"  # 餘額調整（增加）
    ADJUSTMENT_SUB = "adjustment_sub"  # 餘額調整（減少）


class FinanceBudgetPeriodType(StrEnum):
    """預算期間類型 (對應 finance_budgets.period_type)"""

    MONTHLY = "monthly"  # 每月（billing_start_day 1~31 為每期起算日）
    YEARLY = "yearly"  # 每年（billing_start_day 1~12 為起算月份）


class FinanceGoalStatus(StrEnum):
    """財務目標狀態 (對應 finance_goals.status)"""

    ACTIVE = "active"  # 進行中
    COMPLETED = "completed"  # 已完成
    ARCHIVED = "archived"  # 已封存


# ──────────────────────────────────────────────
#  檔案資源
# ──────────────────────────────────────────────


ALLOWED_IMAGE_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/avif",
    }
)

ALLOWED_VIDEO_TYPES: frozenset[str] = frozenset(
    {
        "video/mp4",
        "video/webm",
    }
)

# 素材庫可接受的全部型別；各功能的代表圖仍只收 ALLOWED_IMAGE_TYPES
ALLOWED_MEDIA_TYPES: frozenset[str] = ALLOWED_IMAGE_TYPES | ALLOWED_VIDEO_TYPES


class FilePurpose(StrEnum):
    """檔案用途 (對應 file_resources.purpose)"""

    ATTACHMENT = "attachment"  # 各功能上傳的附件，未被任何內容引用即視為孤兒
    LIBRARY = "library"  # 素材庫永久資產，不綁定任何內容，且永不納入孤兒清除


class BodyGoalType(StrEnum):
    """飲食目標類型 (對應 user_profiles.goal_type / body_metric_logs.goal_type)"""

    CUT = "cut"  # 長期目標為減脂
    MAINTAIN = "maintain"  # 長期目標為體重維持
    BULK = "bulk"  # 長期目標為增肌


class LifeGoalStatus(StrEnum):
    """人生目標狀態 (對應 life_goals.status)"""

    NOT_STARTED = "not_started"  # 未開始
    IN_PROGRESS = "in_progress"  # 進行中
    DONE = "done"  # 已完成


# ──────────────────────────────────────────────
#  約會邀請
# ──────────────────────────────────────────────


class DateInviteStatus(StrEnum):
    """約會邀請任務狀態 (對應 date_invites.status)"""

    OPEN = "open"  # 進行中，收集所有訪客回覆中
    FINALIZED = "finalized"  # host 已綜合大家回覆，定案最終地點與時間
    # （見 DateInvite.finalized_date／finalized_period／DateInviteLocation.is_finalized）


class DateInviteGuestStatus(StrEnum):
    """約會邀請受邀者狀態 (對應 date_invite_guests.status)"""

    PENDING = "pending"  # 尚未填寫
    RESPONDED = "responded"  # 已填寫自己的地點/時間偏好，等 host 綜合大家回覆後定案
    CONFIRMED = "confirmed"  # 定案後，此訪客確認出席最終結果（同一任務可同時有多位，非淘汰式）
    WITHDRAWN = "withdrawn"  # 訪客表示不方便或事後撤回（可從 pending／responded／confirmed 轉入）


class DateInviteTimePeriod(StrEnum):
    """約會邀請時段 (訪客複選回覆／host 定案用，非 DB 欄位型別本身，而是 JSONB 清單與 finalized_period 的值域)"""

    FULL_DAY = "full_day"  # 全天
    MORNING = "morning"  # 上午
    AFTERNOON = "afternoon"  # 下午
    EVENING = "evening"  # 晚上


class DateInviteStyle(StrEnum):
    """約會邀請任務風格 (對應 date_invites.style)：決定訪客端表單頁面的呈現方式與流程。

    NORMAL 為單純選項勾選送出；其餘風格前端改走多步驟（對話／詢問）流程，
    該流程所需的額外參數存於 DateInvite.style_extra，不因新增風格而再改表結構。
    """

    NORMAL = "normal"  # 一般：單純選擇後送出
    CUTE = "cute"  # 特殊可愛：對話式、分步詢問後才整理送出


# ──────────────────────────────────────────────
#  圖片轉換
# ──────────────────────────────────────────────


class ImageTransformStatus(StrEnum):
    """圖片轉換 Job 狀態 (對應 image_transform_jobs.status)"""

    PENDING = "pending"  # 已排入佇列，等待 worker 處理
    SUCCEEDED = "succeeded"  # worker 轉換成功，result_file_id 指向結果圖
    FAILED = "failed"  # worker 回報失敗，或超過逾時仍未完成


# ──────────────────────────────────────────────
#  Shop
# ──────────────────────────────────────────────


class ShippingKind(StrEnum):
    """Shipping Method 與 Shipping Address 的配送種類。"""

    HOME_DELIVERY = "home_delivery"  # 宅配
    STORE_PICKUP = "store_pickup"  # 超商取貨


class ConvenienceStoreBrand(StrEnum):
    """超商取貨品牌；門市代碼須搭配品牌識別。"""

    SEVEN_ELEVEN = "seven_eleven"  # 7-ELEVEN
    FAMILY_MART = "family_mart"  # FamilyMart
    HI_LIFE = "hi_life"  # Hi-Life
    OK_MART = "ok_mart"  # OK


class OrderStatus(StrEnum):
    """Order 的付款狀態，與履約狀態分開（ADR-0016）。"""

    PENDING_PAYMENT = "pending_payment"  # 等待付款
    PAID = "paid"  # 已付款
    CANCELLED = "cancelled"  # 付款前取消
    EXPIRED = "expired"  # 已超過付款期限


class OrderFulfilmentStatus(StrEnum):
    """Order 的履約狀態。"""

    UNFULFILLED = "unfulfilled"  # 尚未出貨
    SHIPPED = "shipped"  # 已出貨
    COMPLETED = "completed"  # 已完成


class PaymentStatus(StrEnum):
    """Payment 的付款嘗試狀態 (ADR-0016)。"""

    PENDING = "pending"  # 等待付款
    SUCCEEDED = "succeeded"  # 付款成功
    FAILED = "failed"  # 付款失敗
    SUPERSEDED = "superseded"  # 已被新的付款嘗試取代
