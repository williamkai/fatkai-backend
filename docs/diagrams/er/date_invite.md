<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：date_invite

- 本 feature 的表：`date_invite_guests`、`date_invite_locations`、`date_invite_responses`、`date_invites`、`date_locations`
- 跨 feature 參照（僅列主鍵）：`file_resources`（file）、`users`（user）

```mermaid
erDiagram
    date_invite_guests {
        INTEGER id PK "主鍵ID"
        INTEGER invite_id FK "所屬約會任務ID"
        VARCHAR(64) token UK "訪客連結用 token（隨機字串）"
        VARCHAR(100) guest_label "建立者自行備註是哪位朋友（訪客不可見）"
        VARCHAR(20) status "受邀者狀態 (pending/responded/confirmed/withdrawn)"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    date_invite_locations {
        INTEGER id PK "主鍵ID"
        INTEGER invite_id FK "約會任務ID"
        INTEGER location_id FK "地點庫ID"
        INTEGER sort_order "顯示順序"
        BOOLEAN is_finalized "是否為此任務最終定案的地點（host 綜合大家回覆後選定，同一任務底下至多一筆）"
        TEXT custom_message "訪客選中此地點時，額外顯示的客製化文字（同一地點在不同任務可各自設定不同文案）"
        JSONB location_snapshot "定案當下的地點資料快照（僅定案那筆有值）；NULL 時退回即時地點"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    date_invite_responses {
        INTEGER id PK "主鍵ID"
        INTEGER guest_id FK "受邀者ID"
        INTEGER selected_location_id FK "選擇的候選地點ID（單選）"
        JSONB selected_time_slots "訪客複選的日期＋時段清單，例如 [{'date': '2026-10-02', 'period': 'full_day'}]；date 須落在所屬任務 available_start_at ~ available_end_at 範圍內，period 值域見 DateInviteTimePeriod"
        TIMESTAMP_WITH_TIME_ZONE submitted_at "送出時間"
        VARCHAR(500) message "訪客文字回覆／建議"
        JSONB response_extra "回覆的額外參數，結構視需求而定；新增參數不應再變更表結構"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    date_invites {
        INTEGER id PK "主鍵ID"
        INTEGER host_user_id FK "建立者ID"
        VARCHAR(200) title "任務標題"
        VARCHAR(20) status "任務狀態 (open/finalized)"
        TIMESTAMP_WITH_TIME_ZONE available_start_at "可赴約時間區間起，供訪客在此區間內選擇實際時間"
        TIMESTAMP_WITH_TIME_ZONE available_end_at "可赴約時間區間迄"
        TIMESTAMP_WITH_TIME_ZONE expires_at "邀請連結有效期限；超過此時間所有訪客 token 一律視為過期"
        DATE finalized_date "定案後的赴約日期，host 綜合所有訪客回覆後決定；status=finalized 時應有值"
        VARCHAR(20) finalized_period "定案後的赴約時段 (full_day/morning/afternoon/evening)；status=finalized 時應有值"
        VARCHAR(20) style "任務風格 (normal/cute)；前端依此決定訪客表單頁面的呈現方式與流程"
        JSONB style_extra "風格專屬的額外參數，結構依 style 而定；新增風格參數不應再變更表結構"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
    }
    date_locations {
        INTEGER id PK "主鍵ID"
        INTEGER host_user_id FK "建立者ID"
        VARCHAR(100) name "地點名稱"
        VARCHAR(255) address "地址"
        TEXT note "備註"
        VARCHAR(2048) image_url "外部圖片網址（與 image_file_id 擇一使用，兩者皆有值時以 image_file_id 為準）"
        INTEGER image_file_id FK "已上傳圖片的檔案資源ID（與 image_url 擇一使用）"
        VARCHAR(2048) map_url "外部地圖連結（如 Google Maps 分享網址），前端點擊開新分頁，不呼叫任何地圖 API"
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
    date_invite_guests }o--|| date_invites : "invite_id"
    date_invite_locations }o--|| date_invites : "invite_id"
    date_invite_locations }o--|| date_locations : "location_id"
    date_invite_responses }o--o| date_invite_locations : "selected_location_id"
    date_invite_responses }o--|| date_invite_guests : "guest_id"
    date_invites }o--|| users : "host_user_id"
    date_locations }o--o| file_resources : "image_file_id"
    date_locations }o--|| users : "host_user_id"
```
