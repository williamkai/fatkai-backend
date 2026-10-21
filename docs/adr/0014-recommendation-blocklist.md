# 推薦黑名單為使用者個人、綁定推薦模組的資料表

## 背景

推薦會出現「冷藏白殼蛋」這類正常人不會當超商餐點的食物。現有排除機制只有分類、廠商、通路、過敏原；單一食物若與正常食物同分類，排除整個分類太粗。`user_preferences` 是整包替換的 JSON，上限約 10 筆，不適合可能長到上百筆、需要單筆新增與移除的清單。

## 決策

- **新增獨立資料表 `food_recommendation_blocklist`（Recommendation Blocklist）**：`user_id`、`food_item_id`、`created_at`，`(user_id, food_item_id)` 唯一。使用者刪除或食物下架時一併清除（外鍵 `ON DELETE CASCADE`）。
- **綁定推薦模組。** Blocklist 的 CRUD 端點與推薦端點同屬 `FOOD_RECOMMENDATION`（`require_module`），受 ADR-0010 全域開關管轄。端點為 `/food-recommendations/blocklist`（GET 列表、POST 加入、DELETE `/{food_item_id}` 移除），掛在推薦路由底下。
- **推薦自動套用。** `RecommendFoodUseCase` 載入候選時以 `NOT EXISTS` 排除該使用者的 Blocklist，前端不必每次帶參數。推薦仍然唯讀；這修正 ADR-0013「後端不讀使用者資料」的範圍：不讀 DietLog 與 MealType 的原則不變，但會讀 Blocklist。
- **只影響推薦。** 不影響食物搜尋、DietLog 與其他使用者。
- 以 Owner scope 查詢；新增不存在或非 Public 的食物回 404／驗證錯誤；重複新增視為冪等（已存在不報錯）。

## 曾考慮的方案

- **塞進 `user_preferences.food_recommendation`：** 沿用現有 PATCH，但整包替換、上限小，單筆操作要先讀再寫。未採用。
- **每次請求由前端帶 `exclude_food_ids`：** 後端不變，但清單要靠前端本機保存，換裝置就消失。保留為日後可選的「本次臨時排除」，不取代 Blocklist。
- **全站 Admin 下架旗標：** 解決資料品質問題，與個人黑名單互補，另開 issue 評估。
