<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：notification

- 本 feature 的表：`push_subscriptions`
- 跨 feature 參照（僅列主鍵）：`users`（user）

```mermaid
erDiagram
    push_subscriptions {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        VARCHAR(500) endpoint "推播服務端點網址"
        VARCHAR(255) p256dh "訂閱公鑰 (P-256 ECDH)"
        VARCHAR(255) auth "訂閱驗證密鑰"
        VARCHAR(255) user_agent "訂閱來源瀏覽器 User-Agent"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    push_subscriptions }o--|| users : "user_id"
```
