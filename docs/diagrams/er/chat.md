<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：chat

- 本 feature 的表：`chat_messages`、`chat_room_members`、`chat_rooms`
- 跨 feature 參照（僅列主鍵）：`users`（user）

```mermaid
erDiagram
    chat_messages {
        INTEGER id PK "主鍵ID"
        INTEGER room_id FK "所屬房間ID"
        INTEGER user_id FK "發送者ID"
        TEXT content "訊息內容"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    chat_room_members {
        INTEGER id PK "主鍵ID"
        INTEGER room_id FK "所屬房間ID"
        INTEGER user_id FK "成員使用者ID"
        VARCHAR(50) display_name "房間內顯示名稱；未設定前不可發言，房間內需唯一"
        TIMESTAMP_WITH_TIME_ZONE banned_at "被房主移除時間 (NULL 代表未被封鎖)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    chat_rooms {
        INTEGER id PK "主鍵ID"
        INTEGER owner_id FK "房主ID"
        VARCHAR(100) name "房間名稱"
        BOOLEAN is_public "是否公開（免密碼即可加入）"
        VARCHAR(255) password_hash "加入密碼雜湊（bcrypt）；公開房間為 NULL"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    chat_messages }o--|| chat_rooms : "room_id"
    chat_messages }o--|| users : "user_id"
    chat_room_members }o--|| chat_rooms : "room_id"
    chat_room_members }o--|| users : "user_id"
    chat_rooms }o--|| users : "owner_id"
```
