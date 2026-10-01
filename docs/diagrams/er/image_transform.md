<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：image_transform

- 本 feature 的表：`image_transform_jobs`、`image_transform_styles`
- 跨 feature 參照（僅列主鍵）：`file_resources`（file）、`users`（user）

```mermaid
erDiagram
    image_transform_jobs {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "建立者ID"
        INTEGER source_file_id FK "原圖檔案資源ID（檔案被 Admin 刪除時為 NULL）"
        INTEGER result_file_id FK "結果圖檔案資源ID（尚未完成、失敗或檔案被刪除時為 NULL）"
        INTEGER style_id FK "轉換風格ID（試跑為 NULL；風格為軟刪除，一般不會變成 NULL）"
        BOOLEAN is_trial "是否為管理員試跑（不屬於任何風格）"
        JSONB params "建立時決定的完整生成參數快照（含實際 seed）；v2 之前的舊資料為 NULL"
        VARCHAR(20) status "Job 狀態 (pending/succeeded/failed)"
        VARCHAR(500) error_message "失敗原因（僅 failed 時有值）"
        TIMESTAMP_WITH_TIME_ZONE started_at "worker 開始處理時間 (UTC)；尚未開始為 NULL，處理逾時由此起算"
        TIMESTAMP_WITH_TIME_ZONE completed_at "完成時間 (UTC)；成功或失敗時寫入"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    image_transform_styles {
        INTEGER id PK "主鍵ID"
        VARCHAR(30) code "風格代碼（建立後不可修改）"
        VARCHAR(50) name "顯示名稱"
        VARCHAR(200) description "風格說明"
        BOOLEAN is_active "是否開放一般使用者選用"
        INTEGER sort_order "排序（小到大）"
        JSONB params "生成參數 (GenerationParams JSON；seed 為 null 代表每次隨機)"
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
    image_transform_jobs }o--o| file_resources : "result_file_id"
    image_transform_jobs }o--o| file_resources : "source_file_id"
    image_transform_jobs }o--o| image_transform_styles : "style_id"
    image_transform_jobs }o--|| users : "user_id"
```
