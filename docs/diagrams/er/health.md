<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：health

- 本 feature 的表：`body_metric_logs`
- 跨 feature 參照（僅列主鍵）：`users`（user）

```mermaid
erDiagram
    body_metric_logs {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "關聯使用者ID"
        DATE record_date "紀錄日期"
        NUMERIC(6__2) weight "體重 (kg)"
        NUMERIC(6__2) height "身高 (cm)"
        NUMERIC(6__2) body_fat "體脂率 (%)"
        VARCHAR(20) activity_level "活動量等級 (sedentary/light/moderate/active/very_active)"
        NUMERIC(8__2) bmr "基礎代謝率快照 (kcal)"
        NUMERIC(8__2) tdee "總熱量消耗快照 (kcal)"
        INTEGER calorie_offset "熱量缺口快照 (kcal，建立時從 UserProfile 帶入)"
        VARCHAR(10) goal_type "飲食目標快照s (cut/maintain/bulk)，建立後一般測量更新不覆寫"
        NUMERIC(8__0) target_calories "目標熱量快照 (kcal) = max(tdee + calorie_offset, bmr)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    body_metric_logs }o--|| users : "user_id"
```
