<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：nutrition

- 本 feature 的表：`diet_logs`、`food_categories`、`food_items`、`food_recommendation_blocklist`、`food_vendor_items`、`food_vendors`
- 跨 feature 參照（僅列主鍵）：`file_resources`（file）、`users`（user）

```mermaid
erDiagram
    diet_logs {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        INTEGER food_item_id FK "原始食物ID (食物刪除後為 NULL，歷史快照仍保留)"
        VARCHAR(20) meal_type "餐別 (breakfast/lunch/dinner/snack)"
        TIMESTAMP_WITH_TIME_ZONE record_at "飲食時間點"
        NUMERIC(8__2) serving_count "攝取份數"
        VARCHAR(100) snapshot_food_name "快照:食物名稱"
        VARCHAR(50) snapshot_brand "快照:品牌"
        VARCHAR(20) snapshot_unit "快照:單位"
        NUMERIC(10__1) logged_calories "總熱量 (kcal)"
        NUMERIC(10__2) logged_protein "總蛋白質 (g)"
        NUMERIC(10__2) logged_fat "總脂肪 (g)"
        NUMERIC(10__2) logged_carbs "總碳水 (g)"
        NUMERIC(10__0) logged_sodium "總鈉 (mg)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    food_categories {
        INTEGER id PK "主鍵ID"
        VARCHAR(30) code UK "穩定代碼 (例如 rice_roll)"
        VARCHAR(30) name "顯示名稱"
        BOOLEAN is_active "是否啟用 (停用後不可再被選用)"
        INTEGER sort_order "顯示排序 (小到大)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    food_items {
        INTEGER id PK "主鍵ID"
        INTEGER parent_id FK "來源食物ID (Fork 來源)"
        VARCHAR(100) name "食物名稱"
        VARCHAR(50) brand "商品品牌 (不是販售通路，通路見 food_vendor_items)"
        INTEGER category_id FK "食物分類ID (系統自有分類)"
        VARCHAR(100) manufacturer "製造商名稱"
        TEXT description "描述與備註"
        NUMERIC(8__2) serving_amount "每份數量"
        VARCHAR(20) serving_unit "單位 (g, ml...)"
        NUMERIC(8__2) total_servings "包裝總份數"
        NUMERIC(10__1) calories "熱量 (kcal)"
        NUMERIC(10__2) protein "蛋白質 (g)"
        NUMERIC(10__2) fat "脂肪總量 (g)"
        NUMERIC(10__2) saturated_fat "飽和脂肪 (g)"
        NUMERIC(10__2) trans_fat "反式脂肪 (g)"
        NUMERIC(10__2) carbohydrates "碳水總量 (g)"
        NUMERIC(10__2) sugar "糖 (g)"
        NUMERIC(10__2) fiber "膳食纖維 (g)"
        NUMERIC(10__0) sodium "鈉 (mg)"
        NUMERIC(10__2) caffeine "咖啡因 (mg)"
        VARCHAR(30)[] allergens "過敏原代碼陣列 (NULL=未知；空陣列=來源標示無過敏原)"
        BOOLEAN is_public "是否公開"
        INTEGER creator_id FK "建立者ID (系統內建食物可為 NULL)"
        INTEGER last_editor_id FK "最後編輯者ID"
        VARCHAR(500) external_image_url "外部圖片網址 (廠商託管；無自己上傳的圖片時使用)"
        INTEGER image_file_id FK "代表圖片檔案ID"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    food_recommendation_blocklist {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        INTEGER food_item_id FK "被排除的食物ID"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    food_vendor_items {
        INTEGER id PK "主鍵ID"
        INTEGER food_item_id FK "食物ID"
        INTEGER vendor_id FK "廠商ID"
        VARCHAR(50) vendor_product_code "廠商自己的商品代碼 (例如全家 CMNO)，匯入時判斷身分用"
        VARCHAR(50) vendor_category_raw "廠商原始分類名稱 (僅保存，不用於篩選)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    food_vendors {
        INTEGER id PK "主鍵ID"
        VARCHAR(30) code UK "穩定代碼 (匯入時指定廠商用，例如 family_mart)"
        VARCHAR(50) name "顯示名稱"
        VARCHAR(30) channel "通路類型 (convenience_store/supermarket/restaurant/street_food/home_cooked/other)"
        BOOLEAN is_active "是否啟用 (停用後不可再被選用)"
        INTEGER sort_order "顯示排序 (小到大)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    file_resources {
        INTEGER id PK "主鍵ID"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    diet_logs }o--o| food_items : "food_item_id"
    diet_logs }o--|| users : "user_id"
    food_items }o--o| file_resources : "image_file_id"
    food_items }o--o| food_categories : "category_id"
    food_items }o--o| food_items : "parent_id"
    food_items }o--o| users : "creator_id"
    food_items }o--o| users : "last_editor_id"
    food_recommendation_blocklist }o--|| food_items : "food_item_id"
    food_recommendation_blocklist }o--|| users : "user_id"
    food_vendor_items }o--|| food_items : "food_item_id"
    food_vendor_items }o--|| food_vendors : "vendor_id"
```
