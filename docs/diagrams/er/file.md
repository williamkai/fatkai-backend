<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：file

- 本 feature 的表：`file_resources`
- 跨 feature 參照（僅列主鍵）：`users`（user）

```mermaid
erDiagram
    file_resources {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "上傳者ID"
        VARCHAR(2048) url "檔案連結 (S3/Local Path)"
        VARCHAR(255) filename "原始檔名"
        VARCHAR(50) file_type "MIME Type (image/jpeg...)"
        VARCHAR(20) purpose "用途：attachment=各功能附件（未被引用即為孤兒）/ library=素材庫永久資產（不納入孤兒清除）"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    file_resources }o--|| users : "user_id"
```
