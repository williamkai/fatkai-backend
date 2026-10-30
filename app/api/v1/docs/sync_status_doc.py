from typing import Any, cast

from app.api.v1.docs.base_doc import AUTH_ERROR_401

BASE_RESPONSES: dict[int | str, dict[str, Any]] = cast(dict[int | str, dict[str, Any]], AUTH_ERROR_401)

GET_STATUS_SUMMARY = "跨模組同步檢查點（PWA 本地鏡像）"
GET_STATUS_DESC = """
## 功能說明
彙總目前這個使用者已開通、且支援 PWA 增量同步的每個模組，各自在伺服器端最新的
`updated_at`（含軟刪除）。前端應在每次啟動時打一次，跟本機各模組的同步游標比對，
只對真的落後的模組才呼叫該模組既有的 `/sync` 端點，避免每次啟動都對全部模組硬拉一輪。

## 涵蓋模組
`BODY_METRIC`、`FOOD_LIB`、`EXERCISE_LIB`、`DIET_LOG`、`WORKOUT_LOG`、`FINANCE`。
`NOTE`／`FILES` 目前沒有 PWA 增量同步端點，即使使用者已開通也不會出現在回應中。

## 回應語意
- `latest_updated_at` 為 `None`：代表這個使用者在伺服器端該模組尚無任何資料（含已刪除），
  裝置端本地鏡像理應也是空的，可視為不需要同步。
- 一般使用者只回傳 `active_modules` 內的模組；未開通的模組不會出現在 `modules` 陣列中。
- Admin 可繞過模組開通，一律回傳全部支援同步的模組（上列六個），與其實際可呼叫的 `/sync` 端點一致。
- `sub_items`：只有 `FINANCE` 會有值（底下帳戶／分類／預算／目標／交易 5 張獨立資料表各自的
  檢查點，`key` 分別是 `account`／`category`／`budget`／`goal`／`transaction`）；其餘模組固定是
  `None`，前端直接用 `latest_updated_at` 判斷即可，不用理會 `sub_items`。
"""
GET_STATUS_RESPONSES: dict[int | str, dict[str, Any]] = BASE_RESPONSES
