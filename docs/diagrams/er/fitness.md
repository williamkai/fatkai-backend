<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：fitness

- 本 feature 的表：`exercises`、`workout_sessions`、`workout_sets`
- 跨 feature 參照（僅列主鍵）：`file_resources`（file）、`users`（user）

```mermaid
erDiagram
    exercises {
        INTEGER id PK "主鍵ID"
        INTEGER parent_id FK "父動作ID (來源/衍生關係)"
        VARCHAR(100) name "動作名稱"
        VARCHAR(50) part "訓練部位"
        VARCHAR(50) exercise_type "動作類型 (槓鈴/啞鈴/機械...)"
        TEXT description "動作說明或備註"
        BOOLEAN is_public "是否公開"
        INTEGER creator_id FK "建立者ID"
        INTEGER last_editor_id FK "最後編輯者ID"
        INTEGER image_file_id FK "代表圖片檔案ID"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    workout_sessions {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        VARCHAR(100) title "訓練標題 (如: 週一推胸日)"
        TEXT note "訓練筆記/心得"
        TIMESTAMP_WITH_TIME_ZONE start_time "開始時間"
        TIMESTAMP_WITH_TIME_ZONE end_time "結束時間"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    workout_sets {
        INTEGER id PK "主鍵ID"
        INTEGER session_id FK "所屬場次ID"
        INTEGER exercise_id FK "動作ID"
        INTEGER set_order "排序順序"
        NUMERIC(8__2) weight "重量 (kg)"
        INTEGER reps "次數"
        NUMERIC(3__1) rpe "自覺強度 (RPE 1-10)"
        INTEGER rest_seconds "休息秒數"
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
    exercises }o--o| exercises : "parent_id"
    exercises }o--o| file_resources : "image_file_id"
    exercises }o--o| users : "creator_id"
    exercises }o--o| users : "last_editor_id"
    workout_sessions }o--|| users : "user_id"
    workout_sets }o--|| exercises : "exercise_id"
    workout_sets }o--|| workout_sessions : "session_id"
```
