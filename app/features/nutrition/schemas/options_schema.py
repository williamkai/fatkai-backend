from app.shared.base_schema import AutoSchema


class NutritionOptionItem(AutoSchema):
    """單一選項：value 為存入資料庫與 API 傳遞的代碼，label 為中文顯示名稱。"""

    value: str
    label: str


class NutritionOptionsRead(AutoSchema):
    """營養模組靜態選項（對應 shared.constants 的 VendorChannel、Allergen）"""

    vendor_channels: list[NutritionOptionItem]
    allergens: list[NutritionOptionItem]
