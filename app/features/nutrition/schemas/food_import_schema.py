from enum import StrEnum
from typing import Literal, Self

from pydantic import AnyUrl, Field, TypeAdapter, ValidationError, field_validator, model_validator

from app.features.nutrition.schemas._decimal_types import (
    MacroApiDecimal,
    RequiredCaloriesApiDecimal,
    RequiredMacroApiDecimal,
    ServingApiDecimal,
    SodiumApiDecimal,
)
from app.shared.base_schema import AutoSchema
from app.shared.constants import Allergen

FOOD_IMPORT_MAX_ITEMS = 500

_ABSOLUTE_URL_ADAPTER: TypeAdapter[AnyUrl] = TypeAdapter(AnyUrl)


class FoodImportStatus(StrEnum):
    """匯入單筆結果狀態"""

    CREATED = "created"
    LINKED = "linked"
    UPDATED = "updated"
    SKIPPED = "skipped"
    FAILED = "failed"


class FoodImportItem(AutoSchema):
    """[匯入項目] 已正規化的廠商商品，由離線腳本產生；API 不認識廠商原始格式"""

    vendor_product_code: str = Field(..., min_length=1, max_length=50, description="廠商商品代碼（如全家 CMNO）")
    manufacturer: str | None = Field(None, max_length=100, description="製造商名稱（資訊欄位，不參與商品身分）")
    name: str = Field(..., min_length=1, max_length=100, description="食物名稱（已人工整理，同廠商需可辨識）")
    brand: str | None = Field(None, max_length=50, description="商品品牌（不是販售通路）")
    category_code: str = Field(..., min_length=2, max_length=30, description="食物分類代碼（須已存在且啟用）")
    vendor_category_raw: str | None = Field(None, max_length=50, description="廠商原始分類名稱")
    serving_amount: ServingApiDecimal = Field(..., gt=0, description="每份數量")
    serving_unit: str = Field(..., min_length=1, max_length=20, description="單位")
    total_servings: ServingApiDecimal = Field(..., gt=0, description="包裝總份數")
    calories: RequiredCaloriesApiDecimal = Field(..., ge=0, description="熱量 (kcal)")
    protein: RequiredMacroApiDecimal = Field(..., ge=0, description="蛋白質 (g)")
    fat: RequiredMacroApiDecimal = Field(..., ge=0, description="脂肪總量 (g)")
    carbohydrates: RequiredMacroApiDecimal = Field(..., ge=0, description="碳水總量 (g)")
    saturated_fat: MacroApiDecimal | None = Field(None, ge=0, description="飽和脂肪 (g)")
    trans_fat: MacroApiDecimal | None = Field(None, ge=0, description="反式脂肪 (g)")
    sugar: MacroApiDecimal | None = Field(None, ge=0, description="糖 (g)")
    fiber: MacroApiDecimal | None = Field(None, ge=0, description="膳食纖維 (g)")
    sodium: SodiumApiDecimal | None = Field(None, ge=0, description="鈉 (mg)")
    caffeine: MacroApiDecimal | None = Field(None, ge=0, description="咖啡因 (mg)")
    allergens: list[Allergen] | None = Field(
        None, max_length=len(Allergen), description="過敏原代碼；null=未知，空陣列=來源標示無過敏原"
    )
    external_image_url: str | None = Field(
        None, max_length=500, description="廠商託管的圖片網址（僅限含主機名稱的 https 絕對網址，原樣儲存）"
    )
    link_to_food_item_id: int | None = Field(
        None,
        ge=1,
        description="人工確認為同一商品的既有 Public FoodItem ID；有值時不建立新食物，只新增此廠商的關聯",
    )

    @field_validator("external_image_url")
    @classmethod
    def validate_https_image_url(cls, value: str | None) -> str | None:
        """須為可解析、含 host 的 https 絕對網址；通過後保留原字串。"""
        if value is None:
            return None
        try:
            parsed = _ABSOLUTE_URL_ADAPTER.validate_python(value)
        except ValidationError as e:
            raise ValueError("external_image_url 必須是有效的 https 網址") from e
        # WHATWG 解析會悄悄修正空白與多餘斜線（如 https:///a.png → host=a.png），這裡要求原字串本身就合法
        malformed = any(c.isspace() for c in value) or not value.lower().startswith("https://")
        if malformed or value[8:9] == "/" or parsed.scheme != "https" or not parsed.host:
            raise ValueError("external_image_url 必須是含主機名稱的 https 網址")
        return value

    @field_validator("allergens")
    @classmethod
    def dedupe_allergens(cls, value: list[Allergen] | None) -> list[Allergen] | None:
        return None if value is None else list(dict.fromkeys(value))


class FoodImportRequest(AutoSchema):
    """[匯入請求] 單一廠商、最多 500 筆、全有或全無"""

    vendor_code: str = Field(..., min_length=2, max_length=30, description="廠商穩定代碼（須已存在且啟用）")
    dry_run: bool = Field(default=False, description="只回報結果，不寫入資料庫")
    on_existing: Literal["skip", "update"] = Field(
        default="skip",
        description=(
            "身分已存在時：skip=略過；update=僅更新來源擁有的欄位；"
            "名稱與品牌只在 update_brand 生效時才改，描述一律不覆蓋，製造商只在新建時寫入"
        ),
    )
    include_edited: bool = Field(
        default=False, description="update 時是否連已被人工編輯過（last_editor_id 非空）的項目一併更新"
    )
    update_forks: bool = Field(
        default=False,
        description=(
            "更新食物時，是否把同樣的變更套用到它的 Private Fork：只改「欄位值仍與更新前的公開值相同」的欄位，"
            "使用者自己調整過的欄位不動；飲食紀錄快照永遠不動。需搭配 on_existing=update"
        ),
    )
    update_brand: bool = Field(
        default=False,
        description=(
            "update 時，項目有填 brand 的食物改用項目的 name 與 brand（補寫品牌並去掉名稱中的品牌前綴）；"
            "改名後名稱＋品牌與其他公開食物衝突則該筆失敗。搭配 update_forks 時，未調整過的 Fork 一併跟著改；"
            "飲食紀錄快照永遠不動。需搭配 on_existing=update"
        ),
    )
    items: list[FoodImportItem] = Field(..., min_length=1, max_length=FOOD_IMPORT_MAX_ITEMS, description="匯入項目")

    @model_validator(mode="after")
    def require_update_for_flags(self) -> Self:
        """include_edited／update_forks／update_brand 只在 update 時有意義；明確拒絕而不是悄悄忽略。"""
        if self.on_existing != "update" and (self.update_forks or self.include_edited or self.update_brand):
            raise ValueError("include_edited、update_forks、update_brand 需搭配 on_existing=update")
        return self


class FoodImportItemResult(AutoSchema):
    """[匯入結果] 單筆處理結果"""

    index: int = Field(..., ge=0, description="項目在請求 items 中的位置（從 0 開始）")
    vendor_product_code: str = Field(..., description="廠商商品代碼")
    name: str = Field(..., description="食物名稱")
    status: FoodImportStatus = Field(..., description="處理結果")
    reason: str | None = Field(None, description="略過或失敗的原因")
    food_item_id: int | None = Field(
        None, description="對應的 Public FoodItem ID（新建立者於寫入後才有；連結者為被連結的食物）"
    )
    forks_updated: int = Field(0, ge=0, description="一併更新的 Private Fork 數量（需 update_forks）")


class FoodImportResult(AutoSchema):
    """[匯入結果] 彙總與逐筆結果"""

    dry_run: bool = Field(..., description="是否為試跑")
    created: int = Field(..., ge=0, description="新建立筆數")
    linked: int = Field(..., ge=0, description="連結到既有食物（只新增廠商關聯）的筆數")
    updated: int = Field(..., ge=0, description="更新筆數")
    skipped: int = Field(..., ge=0, description="略過筆數")
    forks_updated: int = Field(0, ge=0, description="一併更新的 Private Fork 總數")
    failed: int = Field(..., ge=0, description="失敗筆數；非試跑時有任何失敗則整批不寫入")
    items: list[FoodImportItemResult] = Field(..., description="逐筆結果")
