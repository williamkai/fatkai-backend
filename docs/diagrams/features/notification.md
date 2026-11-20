# notification 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`（`docs/adr/` 內 0001～0010 無專屬 Web Push 的決策，僅 `CONTEXT.md` 提及 Realtime push 與 Notification 用詞區分）
- `app/api/v1/endpoints/notification/__init__.py`、`app/api/v1/endpoints/notification/subscription.py`
- `app/api/v1/docs/notification/subscription.py`
- `app/api/v1/api.py`（僅讀路由掛載）
- `app/features/notification/constants.py`
- `app/features/notification/models/push_subscription.py`
- `app/features/notification/repositories/push_subscription_repo.py`
- `app/features/notification/services/notification_service.py`
- `app/integrations/webpush/client.py`（`WebPushClient`、`WebPushResult`）
- `app/features/notification/schemas/push_subscription_schema.py`、`app/features/notification/schemas/options_schema.py`
- `app/features/notification/utils/push_endpoint.py`、`app/features/notification/utils/options.py`
- `app/core/config.py`（`VapidConfig`、`settings.VAPID`）、`app/core/exceptions/types.py`（`NotificationNotConfiguredError`、`DatabaseError`）
- `app/shared/base_repository.py`（`create`／`update_instance`／`delete`）、`app/database/postgres.py`（`save_to_db`）
- `app/use_cases/chat/notify_offline_members_use_case.py`
- `app/use_cases/options/get_app_options_use_case.py`、`app/api/v1/endpoints/options.py`
- `app/api/v1/endpoints/chat/chat_room_ws.py`（呼叫端）、`app/features/chat/services/chat_room_service.py`（`get_online_user_ids`）
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`

## 概觀
- notification feature 負責瀏覽器／PWA 的 Web Push 訂閱管理（`PushSubscription`）與對訂閱裝置送出推播（`NotificationService.send_to_users`）。
- 對外服務：PostgreSQL（`push_subscriptions`）、瀏覽器推播服務（經 `app/integrations/webpush/` 的 `WebPushClient` 以 `pywebpush.webpush_async` 送出，需 VAPID 金鑰）；Service 不直接存取 Redis，訂閱 POST 的限流 guard 會使用 Redis。
- 對外 API 只有訂閱與取消訂閱兩支，路由掛在 `/v1/notifications/subscriptions`；發送推播沒有 HTTP 入口，唯一呼叫端是聊天室 WebSocket 的離線成員通知。
- `endpoint` 全站唯一，並以 `PUSH_SERVICE_HOST_SUFFIXES` 網域白名單限制（防 SSRF），訂閱時與派發前各驗證一次。
- 前端取得 VAPID 公鑰的方式是 `GET /options` 回應中的 `notification.vapid_public_key`（未設定時為 `null`）。

## 1. 訂閱推播（含 endpoint 白名單驗證）
`POST /v1/notifications/subscriptions`，handler 注入 `CurrentUser` 與 `PushSubscriptionWriteRateLimitDep`（每個 IP 每 60 秒 10 次）。body 為 `PushSubscriptionCreate`，其 `validate_push_service_endpoint` 呼叫 `is_allowed_push_endpoint`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant SC as PushSubscriptionCreate
    participant NS as NotificationService
    participant PR as PushSubscriptionRepository
    participant DB as PostgreSQL

    C->>EP: POST notifications/subscriptions
    EP->>EP: CurrentUser 與 Redis 訂閱限流
    EP->>SC: 解析 body 並驗證欄位長度
    SC->>SC: is_allowed_push_endpoint
    alt 不是 https 或有帳密或非 443 埠或網域不在白名單
        SC-->>C: 422 驗證錯誤
    end
    EP->>NS: subscribe current_user data
    NS->>PR: get_by_endpoint
    PR->>DB: SELECT WHERE endpoint
    alt endpoint 已存在
        NS->>PR: update_instance 覆寫 user_id p256dh auth user_agent
        PR->>DB: UPDATE 並 flush 後 refresh
    else 不存在
        NS->>NS: _create_or_recover
        NS->>PR: create 於 begin_nested 內
        PR->>DB: INSERT 並 flush
        opt 併發撞到 UNIQUE 而 DatabaseError 且 cause 為 IntegrityError
            NS->>PR: get_by_endpoint 重查
            NS->>PR: update_instance 覆寫贏得競態的那筆
        end
    end
    NS->>PR: 淘汰本人超過 10 筆的舊訂閱
    NS->>DB: session.commit 唯一一次
    NS-->>EP: PushSubscriptionRead
    EP-->>C: ResponseSchema PushSubscriptionRead
```

- commit 由 `NotificationService.subscribe` 負責，Repository 只 flush（`save_to_db`）。
- 白名單規則（`is_allowed_push_endpoint`）：scheme 必須為 `https`、不得含 username／password、port 只能是 `None` 或 443、hostname 需等於或以 `.` 結尾對應 `fcm.googleapis.com`、`android.googleapis.com`、`push.services.mozilla.com`、`push.apple.com`、`notify.windows.com` 之一（大小寫不敏感，去除結尾點）。
- 冪等與去重：`push_subscriptions.endpoint` 有 `uq_push_subscriptions_endpoint` 唯一約束；同一 endpoint 重複訂閱或換帳號登入，都覆寫既有 row 的歸屬與金鑰，不保留歷史。
- 併發保護：`_create_or_recover` 用 `begin_nested()` 包住 `create`，若 `DatabaseError.__cause__` 為 `IntegrityError` 且重查得到 row 就改為覆寫，否則原樣重拋。
- 權限守衛：POST／DELETE 均需 `CurrentUser`，不要求 Module 或 Turnstile；POST 額外套 Redis 限流，DELETE 未套此依賴。每位 User 最多保留 10 筆訂閱，訂閱提交前淘汰較舊項目。
- 欄位限制：`endpoint` 1～500、`p256dh`／`auth` 1～255、`user_agent` 至多 255。

## 2. 取消訂閱與失效訂閱清理
主動取消：`DELETE /v1/notifications/subscriptions`，`endpoint` 放在 JSON body（`PushSubscriptionDelete`），不放 URL（避免進 access log）。被動清理見第 3 節（404／410 時刪除）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant NS as NotificationService
    participant PR as PushSubscriptionRepository
    participant DB as PostgreSQL

    C->>EP: DELETE notifications/subscriptions body endpoint
    EP->>NS: unsubscribe current_user.user_id endpoint
    NS->>PR: delete_by_owner_and_endpoint
    PR->>DB: DELETE WHERE user_id AND endpoint
    PR->>PR: flush 並 expire_all
    PR-->>NS: rowcount 大於 0 為 true
    NS->>DB: session.commit
    NS-->>EP: bool
    EP-->>C: ResponseSchema bool
```

- commit 由 `NotificationService.unsubscribe` 負責。
- owner-scoped：條件同時含 `user_id` 與 `endpoint`；不屬於自己的 endpoint 視同不存在，回傳 `false`，不拋錯（見 docs `UNSUBSCRIBE_DESC`）。
- 取消訂閱的 body 只驗長度（1～500），未套用白名單驗證。

## 3. 發送推播與例外分類
無 HTTP 入口，由 `NotificationService.send_to_users(user_ids, payload)` 觸發（呼叫端見第 4 節）。各裝置以 `asyncio.gather` 併發送出（純網路 I/O），送出結果再序列處理 DB 清理。

```mermaid
flowchart TD
    A[send_to_users] --> B{WebPushClient.is_configured<br/>VAPID public_key 與 private_key 皆有值}
    B -- 否 --> X[拋 NotificationNotConfiguredError]
    B -- 是 --> C[list_by_user_ids 取得所有訂閱]
    C --> C1[建立不可變 _PushTarget 快照]
    C1 --> C2[rollback 結束讀交易 釋放 DB 連線]
    C2 --> D[asyncio.gather 併發 _send_one]
    D --> E{is_allowed_push_endpoint}
    E -- 否 --> E1[warning 已跳過 回傳 None]
    E -- 是 --> F[WebPushClient.send 呼叫 webpush_async<br/>data 為 payload JSON<br/>VAPID private_key 與 sub<br/>timeout 10 秒]
    F -- 成功 --> R0[回傳 DELIVERED]
    F -- WebPushException 404 或 410 --> R1[回傳 EXPIRED]
    F -- WebPushException 其他狀態碼 --> R2[回傳 REJECTED 與 status_code]
    F -- 逾時 連線失敗 其他 Exception --> R3[回傳 FAILED]
    R0 --> G[序列迴圈 _handle_send_result]
    R1 --> G
    R2 --> G
    R3 --> G
    G --> H{outcome 為 EXPIRED}
    H -- 是 --> I[subscription_repo.delete 刪除該訂閱<br/>回傳 True]
    H -- 否 --> J[非 DELIVERED 時 warning 推播發送失敗已跳過<br/>回傳 False]
    I --> K{任一筆已刪除}
    J --> K
    K -- 是 --> L[session.commit 迴圈外統一一次]
    K -- 否 --> M[結束 不 commit]
```

- 重試策略：無重試。`WebPushClient` 的 `_PUSH_TIMEOUT_SECONDS = 10`，逾時與網路層例外一律記錄後跳過（程式註解說明：呼叫鏈與 WebSocket 收訊迴圈共用同一個 `AsyncSession`，重試會放大卡住時間）。
- 結果分類在 `WebPushClient.send`：`WebPushException` 的 `response.status` 為 404／410 回傳 `EXPIRED`，其餘狀態碼回傳 `REJECTED`；逾時、連線失敗與其他 `Exception` 回傳 `FAILED`。`NotificationService._handle_send_result` 只在 `EXPIRED` 時刪除訂閱，`REJECTED`／`FAILED` 只記 warning。
- commit 由 `NotificationService.send_to_users` 負責，且僅在有訂閱被刪除時 commit 一次；Repository 只 flush。
- 冪等與鎖：未使用鎖；DB 寫入只在 gather 之後序列進行，因同一 `AsyncSession` 不可併發。
- Service 的 log 只帶 `subscription_id`、`outcome`、`status_code`；`call_external` 另記 `vendor`、`operation`、`duration_ms`、`exception_type`，兩者都未帶 endpoint 或金鑰。
- 未設定 VAPID 時的例外類別為 `NotificationNotConfiguredError`（`BusinessError` 子類，code `NOTIFICATION_NOT_CONFIGURED`）。
- payload（`PushNotificationPayload`）：`title` 1～100、`body` 1～500、`url` 至多 500 且可為 None。

## 4. 呼叫端觸發點總覽
`NotificationService.send_to_users` 在 `app/` 內唯一的呼叫者是 `NotifyOfflineMembersUseCase.execute`，而該 Use Case 唯一的呼叫者是聊天室 WebSocket `chat_room_ws.py` 的 `_notify_offline_members`。另 `GetAppOptionsUseCase` 只讀取 VAPID 公鑰，不發送推播。

```mermaid
flowchart TD
    subgraph WS[聊天室 WebSocket chat_room_ws.py]
        W1[_run_room_connection 收訊迴圈] --> W2[_handle_incoming_message]
        W2 --> W3{發言 rate limit 與 JSON 驗證}
        W3 -- 未通過 --> W3E[_send_error 只回該連線]
        W3 -- 通過 --> W4[_send_message_or_close<br/>assert_session_not_revoked<br/>message_service.send_message]
        W4 -- 回傳 None --> W4E[不推播]
        W4 -- 寫入成功 --> W5[_notify_offline_members]
    end
    W5 --> U[NotifyOfflineMembersUseCase.execute]
    U --> U1[member_repo.list_by_room]
    U --> U2[room_service.get_online_user_ids<br/>Redis Hash 值大於 0 為在線]
    U1 --> U3[篩選 banned_at 為空 且非發送者 且不在線]
    U2 --> U3
    U3 --> U4{target_user_ids 為空}
    U4 -- 是 --> U5[直接 return]
    U4 -- 否 --> U6[組 PushNotificationPayload<br/>title 聊天室新訊息<br/>body 顯示名稱加內容 超過 80 字截斷加省略號<br/>url 為 chat/room_id]
    U6 --> S[NotificationService.send_to_users 見第 3 節]
    S -- 任何 Exception --> W6[_notify_offline_members 記 warning<br/>不影響已送出的訊息]

    subgraph OPT[前端取得公鑰]
        O1[GET options CurrentUser] --> O2[GetAppOptionsUseCase.execute]
        O2 --> O3[build_notification_options<br/>settings.VAPID.public_key 或 None]
    end
```

- Use Case 為純讀取加派送，不寫聊天室資料；commit 由 `NotificationService`（僅刪除失效訂閱時）負責。
- `_notify_offline_members` 以 `except Exception` 包住整個 Use Case，因此 `NotificationNotConfiguredError`、`DatabaseError` 等都只會被記錄為 warning，不會傳回 WebSocket 連線。
- 「在線」判斷依賴聊天室在線 Redis Hash（`chat_room_online_members_key`）；notification feature 本身不直接存取 Redis。
- 每處理完一個 frame，收訊迴圈會呼叫 `room_service.release_transaction()`。

## 5. 狀態機
`PushSubscription` 沒有狀態欄位，只有「存在／不存在」兩種，且轉換已在第 1～3 節涵蓋，故不另畫 `stateDiagram-v2`。

## 觀察（非圖）
- `app/features/notification/services/notification_service.py:43`：`subscribe` 以 `get_by_endpoint(obj_in.endpoint)` 查詢，未以 `user_id` 做 owner scope；命中他人 row 時於第 45 行直接覆寫 `user_id` 等欄位。model 註解（`push_subscription.py:20-21`）與 docs（`app/api/v1/docs/notification/subscription.py:11`）都明說此為刻意設計。AGENTS.md 的 IDOR 規則寫「never read or mutate a User-owned resource by id alone」。
- `app/features/notification/repositories/push_subscription_repo.py:13-15`、`:17-21`：`get_by_endpoint`、`list_by_user_ids` 未帶 owner 條件（`list_by_user_ids` 以傳入的 user_ids 過濾）。
- `app/features/notification/services/notification_service.py:73`、`:74`、`:126`：推播前保存不可變快照及訂閱 ID，失效訂閱依預先保存的 ID 序列刪除，避免 `BaseRepository.delete()` 的 `expire_all()` 後再讀取 ORM 屬性。
- `app/integrations/webpush/client.py:64`：`WebPushClient.send` 內使用 `except Exception`，把單一訂閱的失敗轉成 `FAILED` 結果回傳（有註解說明理由），由 `NotificationService._handle_send_result` 記 log；AGENTS.md 寫 “never swallow errors”。
- `app/integrations/webpush/client.py:61`：`WebPushException` 若 `error.response` 為 `None`，`getattr(error.response, "status", None)` 得到 `None`，結果為 `REJECTED`，不會刪除訂閱。
- `app/features/notification/schemas/push_subscription_schema.py:36-41`：`PushSubscriptionDelete.endpoint` 未套用白名單驗證（僅長度）。
- `CONTEXT.md:115`：Realtime push 的 `_Avoid_` 寫「Notification (this is in-room live sync, not a User-facing notification feature)」，而本 feature 名稱即 notification。
- `app/features/notification/services/notification_service.py:40-57`：`subscribe` 內 `update_instance`／`create` 已 flush 與 `refresh` 後才 `commit()`，commit 僅一次，符合規則；此項僅陳述事實。

## 待確認
- `WebPushException.response` 的實際型別與 `status` 屬性（`pywebpush` 套件內部）未讀，`app/integrations/webpush/client.py:61` 的 `getattr(..., "status", None)` 是否對應 `requests`／`aiohttp` 回應物件，需查套件原始碼確認。
- `webpush_async` 對 `timeout` 逾時實際拋出的例外類型（是否為內建 `TimeoutError`）未在套件內確認；`WebPushClient.send` 對逾時與一般 `Exception` 一律回傳 `FAILED`。
- `docs/decisions/known-design-decisions.md` §1、§10、§20（程式註解引用）未讀，未核對其內容。
- 未檢查 `tests/` 內對本流程的覆蓋；未讀 `app/features/chat/services/chat_message_service.py` 的 `send_message` 內部行為（僅依 `chat_room_ws.py` 註解）。
- 全站是否有全域 middleware 級 rate limit 未涵蓋（本次只讀 notification 相關檔案，未讀 `app/core/factory.py`）。
- `NotificationService.send_to_users` 是否還有非 `app/` 目錄（例如 `workers/`、`scripts/`）的呼叫者未搜尋。
