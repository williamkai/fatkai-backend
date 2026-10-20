from typing import Any, cast

from app.api.v1.docs.base_doc import doc_from_exc
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES
from app.core.exceptions.types import RateLimitError

RECOMMEND_SUMMARY = "取得食物推薦"
RECOMMEND_DESC = """
無狀態、唯讀的食物推薦；不讀取飲食紀錄，也不寫入資料庫。呼叫端提供營養素範圍、搭配方式與篩選條件，
回傳推薦搭配（Recommendation Bundle）與候選池（Recommendation Pool）。

**目前回傳固定的範例資料**（結構與最終契約一致，`warnings` 會註明），供前端先行對接。

**請求**
- `nutrient_ranges`：`calories`／`protein`／`fat`／`carbohydrates` 各有 `min`／`max`，皆可省略；未設定即不限制。
  範圍針對整組搭配的**整包**營養素加總，`min` 大於 `max` 回 422。
- `templates`：1～3 個搭配方式；每個含 1～3 個 `slots`，Slot 的 `category_ids` 為可選的食物分類篩選（空＝不限）。
- `filters`：分類、廠商、通路的包含／排除各清單最多 10 個。
  `exclude_allergens` 不受此限，可一次排除全部過敏原；過敏原未知的食物排除過敏原時一律排除。
- `bundle_count`（預設 5、最大 10）、`pool_size`（預設 20、最大 50）。
- `seed`：可省略；省略時後端產生並隨回應回傳。傳入舊值可重現同一批，換新值即「換一批」。

**回應**
- 食物卡同時帶整包（`package_nutrition`）與每份（`serving_nutrition`）營養素及 `total_servings`。
- `bundles[].totals` 由後端以 Decimal 加總；`pools` 依 `template_index`＋`slot_index` 分組，其動態加總由前端負責。
- 找不到合格搭配時仍回 200，`bundles` 為空並以 `warnings` 說明。前端文案請勿承諾「現在一定買得到」。

須持有 **FOOD_RECOMMENDATION** 模組（管理員免檢），不需要 FOOD_LIB 或 DIET_LOG。
每個 IP 每分鐘最多 10 次，超過回 429；模組被全域停用時回 503。
"""

_EXAMPLE_NUTRIENTS_ONIGIRI = {"calories": 180.0, "protein": 6.5, "fat": 3.2, "carbohydrates": 32.0}
_EXAMPLE_NUTRIENTS_SOYMILK = {"calories": 70.0, "protein": 6.0, "fat": 3.5, "carbohydrates": 2.0}
_EXAMPLE_ONIGIRI = {
    "food_id": 1,
    "name": "鮪魚飯糰",
    "source_label": "全家｜全家",
    "image_url": None,
    "category_id": None,
    "category_name": None,
    "allergens": None,
    "serving_amount": 120.0,
    "serving_unit": "g",
    "total_servings": 1.0,
    "package_nutrition": _EXAMPLE_NUTRIENTS_ONIGIRI,
    "serving_nutrition": _EXAMPLE_NUTRIENTS_ONIGIRI,
}
_EXAMPLE_SOYMILK = {
    "food_id": 2,
    "name": "無糖豆漿",
    "source_label": "全家｜全家",
    "image_url": None,
    "category_id": None,
    "category_name": None,
    "allergens": None,
    "serving_amount": 300.0,
    "serving_unit": "g",
    "total_servings": 2.0,
    "package_nutrition": {"calories": 140.0, "protein": 12.0, "fat": 7.0, "carbohydrates": 4.0},
    "serving_nutrition": _EXAMPLE_NUTRIENTS_SOYMILK,
}
_RECOMMEND_EXAMPLE = {
    "result": True,
    "code": "SUCCESS",
    "message": "Success",
    "data": {
        "seed": 1234567,
        "bundles": [
            {
                "template_index": 0,
                "items": [_EXAMPLE_ONIGIRI, _EXAMPLE_SOYMILK],
                "totals": {"calories": 320.0, "protein": 18.5, "fat": 10.2, "carbohydrates": 36.0},
            }
        ],
        "pools": [
            {"template_index": 0, "slot_index": 0, "items": [_EXAMPLE_ONIGIRI]},
            {"template_index": 0, "slot_index": 1, "items": [_EXAMPLE_SOYMILK]},
        ],
        "warnings": ["目前為固定範例資料，尚未依請求條件運算"],
    },
}
RECOMMEND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | doc_from_exc(RateLimitError, description="呼叫次數超過限制")
    | {
        200: {
            "description": "食物推薦結果（目前為固定範例）",
            "content": {"application/json": {"example": _RECOMMEND_EXAMPLE}},
        }
    },
)
