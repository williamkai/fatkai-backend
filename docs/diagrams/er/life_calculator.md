<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：life_calculator

- 本 feature 的表：`life_calculator_people`、`life_goals`
- 跨 feature 參照（僅列主鍵）：`users`（user）

```mermaid
erDiagram
    life_calculator_people {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "關聯使用者ID（追蹤名單的擁有者）"
        VARCHAR(50) relation_label "關係/稱謂，例如：自己、媽媽、阿公"
        DATE birthday "生日"
        VARCHAR(10) gender "性別 (M/F/O)，供之後平均餘命查表使用"
        INTEGER expected_age "手動覆寫的預計壽命（歲）；NULL 代表前端改用內政部簡易生命表的性別平均餘命預設值"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    life_goals {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "關聯使用者ID"
        INTEGER person_id FK "綁定的追蹤對象ID（NULL 代表自己的通用目標）"
        VARCHAR(200) title "目標標題"
        DATE target_date "目標日期"
        VARCHAR(20) status "目標狀態 (not_started/in_progress/done)"
        TEXT note "備註/進度紀錄"
        INTEGER target_quantity "量化目標總量（例如背 10000 個單字的 10000）；NULL 代表此目標不量化"
        INTEGER current_quantity "量化目標目前累積量；target_quantity 為 NULL 時同為 NULL"
        VARCHAR(20) quantity_unit "量化單位，例如：單字、公里、頁"
        INTEGER quantity_step "卡片快速加減量的步進值（例如一次 +10）；target_quantity 為 NULL 時同為 NULL"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    life_calculator_people }o--|| users : "user_id"
    life_goals }o--o| life_calculator_people : "person_id"
    life_goals }o--|| users : "user_id"
```
