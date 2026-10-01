<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：note

- 本 feature 的表：`comments`、`note_file_attachments`、`notes`
- 跨 feature 參照（僅列主鍵）：`file_resources`（file）、`users`（user）

```mermaid
erDiagram
    comments {
        INTEGER id PK "主鍵ID"
        INTEGER note_id FK "所屬筆記ID"
        INTEGER user_id FK "留言者ID"
        INTEGER parent_comment_id FK "父留言ID；僅能指向頂層留言（不支援巢狀回覆）"
        BOOLEAN is_anonymous "是否匿名顯示（仍會記錄真實 user_id，供後台追溯濫用）"
        TEXT content "留言內容"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    note_file_attachments {
        INTEGER id PK "主鍵ID"
        INTEGER note_id FK "筆記ID"
        INTEGER file_resource_id FK "檔案資源ID"
        INTEGER sort_order "圖片在筆記內容中首次出現的順序"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    notes {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        VARCHAR(200) title "標題"
        TEXT content "內容"
        JSONB tags "標籤 (JSON 陣列格式)"
        VARCHAR(20) visibility "可見性: private | profile | public | pending | rejected"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    file_resources {
        INTEGER id PK "主鍵ID"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    comments }o--o| comments : "parent_comment_id"
    comments }o--|| notes : "note_id"
    comments }o--|| users : "user_id"
    note_file_attachments }o--|| file_resources : "file_resource_id"
    note_file_attachments }o--|| notes : "note_id"
    notes }o--|| users : "user_id"
```
