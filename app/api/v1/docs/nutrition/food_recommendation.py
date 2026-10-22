from typing import Any, cast

from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.api.v1.docs.nutrition._shared import BASE_RESPONSES
from app.core.exceptions.types import RateLimitError

RECOMMEND_SUMMARY = "取得食物推薦"
RECOMMEND_DESC = """
無狀態、唯讀的食物推薦；不讀取飲食紀錄，也不寫入資料庫。呼叫端提供營養素範圍，
回傳推薦搭配（Recommendation Bundle）。

**目前支援範圍**
- 最多 3 個 `templates`，每個 Template 最多 3 個 `slots`；超過回 422。

**請求**
- `nutrient_ranges`：`calories`／`protein`／`fat`／`carbohydrates` 各有 `min`／`max`，皆可省略；未設定即不限制。
  範圍針對**整包**營養素（每份 × 包裝總份數；熱量取 1 位、三大營養素取 2 位小數，四捨五入），邊界含等於，
  `min` 大於 `max` 回 422。
- `bundle_count`（預設 5、最大 10）：**每個 Template 各自**最多回傳這麼多組，總組數最多為 Template 數 × `bundle_count`；
  每組以 `template_index` 標示所屬 Template。`pool_size`（預設 20、最大 50）：每個 Slot 的候選池大小。
- `seed`：可省略；省略時後端產生並隨回應回傳。相同候選資料、相同請求與相同 `seed` 必得相同搭配；
  換新 `seed` 允許得到不同搭配（不保證一定不同）。

**篩選**
- `filters` 與 Slot 的 `category_ids` 皆生效；Category、Vendor、Vendor Channel 可包含或排除。
  Slot 與 `filters.category_ids` 同時指定時取交集；指定 Vendor／Channel 時，只推薦該廠商／通路（啟用中）販售的食物。
- `exclude_allergens`：宣告含該過敏原的食物排除；過敏原為 null（未知）的食物一律排除，
  被排除的數量寫在 `warnings`。沒有排除過敏原的請求不受此規則影響。

**候選與排序**
- 候選只含 Public 食物，且至少有一個啟用中、未刪除的 Vendor 關聯；Fork、私人與軟刪除食物不納入。
- 先以整包營養素過濾範圍，再評分（越低越好，只計有設範圍的營養素；蛋白質權重 2，其餘 1）：
  雙邊皆設時為與區間中心的相對偏差（中心 0、邊緣 1；`min` 等於 `max` 為 0）；
  **單邊只設一個界限時，以該界限為錨點，偏好「接近界限」**（偏差 = |值 − 界限| / 界限，界限為 0 時為 0），
  不會持續追求更多蛋白質或更少脂肪；兩邊都未設則不計分。
- 取分數最低的前 30%（⌈N × 30%⌉，至少 1 個，N 為整組搭配落在所有範圍內的數量）為候選帶，
  以 `seed` 在帶內抽樣；候選帶只建立一次，湊不滿組數時不重算，改以 `warnings` 說明。
  各搭配互不相同，組內食物不重複；單 Slot 時每個食物至多出現一次，多 Slot 時同一 Template 的各組搭配間
  同一食物最多出現 2 次。
- 多 Slot 採窮舉加剪枝：每個 Slot 進入窮舉的候選最多 40 個，超過時以 `seed` 抽樣縮小（不報錯，`warnings` 會提示）；
  單 Slot 不受此上限。Slot 的 `category_ids` 各自生效。

**回應**
- 食物卡同時帶整包（`package_nutrition`）與每份（`serving_nutrition`）營養素及 `total_servings`。
- `max_quantity`（預設 1、最大 3）：每個食物最多購買幾包。預設只買 1 包；只有買 1 包湊不滿 `bundle_count` 組時，
  才會嘗試 2 包以上（例如單包 200 kcal、要求 400 kcal 時推薦買 2 包）。食物卡 `quantity` 為建議購買包數，
  `package_nutrition` 仍是單包；`totals` 已計入購買包數。
- `bundles[].totals` 由後端以 Decimal 加總整組各食物的整包營養素；`items` 依 Slot 順序排列。
- `pools`（Recommendation Pool）依 `(template_index, slot_index)` 分組（序號從 0 起算），每組最多 `pool_size` 個食物卡，
  供前端自行搭配：只剔除「單品整包就超過任一 `max`」的食物，**不要求單品達標 `min`**；
  仍須符合該 Slot 的 `category_ids` 與全域 `filters`
  （含過敏原排除）。Pool 以 `seed` 另用獨立亂數抽樣，相同候選資料、請求與 `seed` 得到相同 Pool，且不影響 `bundles`。
  多 Slot 的 40 候選上限只限制窮舉，Pool 從全部合格食物中抽取。
- 多個 Template 時，各 Template 的 `warnings` 會加上「Template N：」前綴（N 從 0 起算，對應 `template_index`）；
  單一 Template 平常不加前綴，但找不到任何搭配時一定會指出 Template。
- 沒有任何搭配落在所有範圍內時仍回 200，`bundles` 為空並以 `warnings` 指出是哪個 Template；此時 `pools` 照常回傳。
  Pool 與 `bundles` 共用同一個運算逾時，逾時只回已完成的 Slot 群組並加截斷提示。前端文案請勿承諾「現在一定買得到」。

候選會自動排除目前使用者「推薦黑名單」內的食物（見 `/food-recommendations/blocklist`），`bundles` 與 `pools` 皆適用。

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
    "quantity": 1,
    "package_nutrition": _EXAMPLE_NUTRIENTS_ONIGIRI,
    "serving_nutrition": _EXAMPLE_NUTRIENTS_ONIGIRI,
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
                "items": [_EXAMPLE_ONIGIRI],
                "totals": _EXAMPLE_NUTRIENTS_ONIGIRI,
            }
        ],
        "pools": [{"template_index": 0, "slot_index": 0, "items": [_EXAMPLE_ONIGIRI]}],
        "warnings": [],
    },
}
RECOMMEND_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(RateLimitError, description="呼叫次數超過限制")
    | {
        200: {
            "description": "食物推薦結果",
            "content": {"application/json": {"example": _RECOMMEND_EXAMPLE}},
        }
    },
)
