# chat 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`、`docs/decisions/known-design-decisions.md`（僅 §42、§43、§47 與 chat 相關段落）
- `app/api/v1/endpoints/chat/__init__.py`、`app/api/v1/endpoints/chat/chat_room.py`、`app/api/v1/endpoints/chat/chat_message.py`、`app/api/v1/endpoints/chat/chat_room_ws.py`
- `app/features/chat/constants.py`、`app/features/chat/realtime_guard.py`
- `app/features/chat/models/chat_room.py`、`app/features/chat/models/chat_room_member.py`、`app/features/chat/models/chat_message.py`
- `app/features/chat/repositories/chat_room_repo.py`、`app/features/chat/repositories/chat_room_member_repo.py`、`app/features/chat/repositories/chat_message_repo.py`
- `app/features/chat/schemas/chat_room_schema.py`、`app/features/chat/schemas/chat_message_schema.py`
- `app/features/chat/services/chat_room_service.py`、`app/features/chat/services/chat_message_service.py`
- `app/use_cases/chat/kick_member_use_case.py`、`app/use_cases/chat/notify_offline_members_use_case.py`、`app/use_cases/chat/__init__.py`
- `app/core/realtime/registry.py`、`app/core/realtime/subscriber.py`、`app/core/realtime/publisher.py`、`app/core/realtime/connection_manager.py`、`app/core/realtime/_constants.py`
- `app/core/rate_limit.py`、`app/core/request_ip.py`、`app/core/config.py`（`RateLimitConfig`、`RealtimeConfig` 相關欄位）
- `app/core/exceptions/types.py`（`ChatRoomBannedError`、`ChatRoomPasswordError`）
- `app/core/setup/lifespan.py`（僅 realtime 啟停呼叫處）
- `app/api/dependencies/guards/auth.py`（`get_ws_current_user`）、`app/api/dependencies/guards/rate_limit.py`、`app/api/dependencies/guards/permissions.py`（`require_module`）
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`
- `app/features/auth/services/auth_service.py`（`get_current_user`、`assert_session_not_revoked`）
- `app/features/notification/services/notification_service.py`（`send_to_users`）
- `app/shared/base_repository.py`（`get_by_id`、`soft_delete`）

Redis Pub/Sub、`ConnectionManager`、`RealtimeSubscriber` 的通用機制已在 `docs/diagrams/features/note.md` 畫過，本文件只畫 chat 特有部分（`chat:{room_id}:events` 頻道、`ChatRecipientGuard`、自訂 close code、在線名單）。

## 概觀
- chat feature 負責聊天室（ChatRoom）、成員（ChatRoomMember）與訊息（ChatMessage）；訊息「建立」只走 WebSocket，編輯、刪除、歷史列表走 REST。
- 對外服務：PostgreSQL、Redis（rate limit、Pub/Sub 頻道 `chat:{room_id}:events`、在線名單 Hash `chat_room_online:{room_id}`、token 撤銷檢查）、Web Push（經 `NotificationService`）。
- 所有需讓其他連線看到的狀態變更，都在 DB commit 之後才 `publish_event()`，發布失敗只記警告不往外拋（`publisher.py`）。
- 跨 feature 協調放在 `app/use_cases/chat/`：`KickMemberUseCase`（需查 user feature 判斷目標是否 admin）、`NotifyOfflineMembersUseCase`（需呼叫 notification feature）。
- 只有「建立聊天室」需要 `CHAT` module（`require_module(ModuleCode.CHAT)`）；列表、詳情、加入、發言不要求。

## 1. 聊天室管理（建立／改名改密碼／刪除／設定暱稱／解除封鎖）
REST 端點掛載於 `/v1/chat/rooms`：`POST ""` 建立、`PATCH /{room_id}` 更新、`DELETE /{room_id}` 刪除、`PATCH /{room_id}/me` 設定暱稱、`POST /{room_id}/members/{user_id}/unban` 解除封鎖。以下以建立與刪除為主軸，其餘同型。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant RL as RateLimitDep
    participant RS as ChatRoomService
    participant DB as PostgreSQL
    participant R as Redis

    C->>EP: POST chat rooms
    EP->>RL: ChatRoomCreateRateLimitDep
    RL->>R: sliding window bucket chat_room_create
    EP->>EP: require_module CHAT
    EP->>RS: create_room
    RS->>RS: 非空密碼則 await hash_password_async
    RS->>DB: room_repo.create owner_id name is_public password_hash
    RS->>DB: session.commit
    RS-->>EP: ChatRoomListItemRead member_count 0 online_count 0
    EP-->>C: ResponseSchema

    C->>EP: DELETE chat rooms room_id
    EP->>RS: delete_room
    RS->>RS: _get_room_or_raise 不存在拋 NotFoundError
    alt 非 admin 且非 owner
        RS-->>EP: AccessDeniedError
    else 有權限
        RS->>DB: room_repo.soft_delete
        RS->>DB: session.commit
        RS->>R: publish_force_disconnect 整房 code 1001
    end
    EP-->>C: ResponseSchema None
```

- commit 由 `ChatRoomService` 負責（每個公開寫入方法一次），Repository 只 flush；此路徑沒有 Use Case。
- `ChatRoomCreate` 的 `model_validator` 規定：非公開房間必須有密碼，公開房間不可有密碼；建立或更新密碼的下限為 `CHAT_ROOM_PASSWORD_MIN_LENGTH`（8 字），既有較短密碼不回寫變更。`update_room` 對公開房間帶 `password` 會拋 `BusinessError`。
- 權限：`update_room`、`delete_room`、`unban_member` 皆為 `current_user.is_admin` 或 `user_id == room.owner_id`，否則 `AccessDeniedError`。
- Redis 用途：建立房間的 rate limit（`_RATE_LIMIT.chat_room_create_times`／`chat_room_create_seconds`，預設 10 次／60 秒，bucket `chat_room_create`）；刪除後的強制斷線發布。
- `set_display_name`：需為未封鎖成員；先 `is_display_name_taken` 檢查，併發時由 `uq_chat_room_members_room_display_name` 唯一索引擋下，`IntegrityError` 轉成 `ConflictError`；commit 後發布 `member_list_changed`。
- `unban_member`：目標不是成員拋 `NotFoundError`，未被封鎖拋 `ConflictError`；把 `banned_at` 設回 `None`，commit 後發布 `member_list_changed`。
- 刪除是軟刪除（`ChatRoom` 有 `SoftDeleteMixin`），只標記房間 `deleted_at`，成員與訊息列未在此路徑處理。

## 2. 房間讀取（列表／詳情／成員清單／歷史訊息）
`GET /v1/chat/rooms`（分頁）、`GET /v1/chat/rooms/{room_id}`、`GET /v1/chat/rooms/{room_id}/members`（分頁）、`GET /v1/chat/rooms/{room_id}/messages`（cursor 分頁）。

```mermaid
flowchart TD
    A[GET rooms] --> B[room_repo.list_rooms 分頁 排除軟刪除]
    B --> C[member_repo.count_members_by_room_ids 一次查全部]
    C --> D[_batch_online_counts Redis pipeline HGETALL]
    D --> E[過濾 value 大於 0 才算在線]
    E --> F[PageData ChatRoomListItemRead]

    G[GET rooms room_id] --> H[get_room_detail]
    H --> I{is_privileged 或 active member}
    I -- 是 --> J[online_user_ids 完整清單]
    I -- 否 --> K[online_user_ids 空清單]
    H --> L[is_banned 只對非 privileged 且 banned_at 不為空]

    M[GET members] --> N{privileged}
    N -- 是 --> O[include_banned true]
    N -- 否 --> P{自己是未封鎖成員}
    P -- 否 --> Q[AccessDeniedError]
    P -- 是 --> R[include_banned false]

    S[GET messages] --> T[_get_active_member_or_raise]
    T --> U[message_repo.list_before id 由新到舊 不過濾軟刪除]
    U --> V[map_display_names_by_user_ids 批次取暱稱]
    V --> W[已刪除者 content 設 null]
```

- 讀取路徑無 commit。
- 在線人數來自 Redis Hash，判定規則是 value 大於 0（不可用 `HLEN`／`HKEYS`），詳見第 6 節。
- 訊息的 `display_name` 於讀取時即時查成員現況，不是快照（`map_display_names_by_user_ids`）。
- `list_messages` 限制：`limit` 預設 100、`ge=1 le=100`（`ChatMessageListParams`）。
- `GET rooms` 端點以 `_: CurrentUser` 要求登入，但不要求 `CHAT` module。

## 3. WebSocket 握手、加入房間與密碼
WebSocket 路徑 `/v1/chat/rooms/{room_id}/ws`（`chat_room_ws.py` 掛在 `/chat/rooms` 前綴下）；私人房間的密碼以 query string `?password=` 傳入，每次連線都重新驗證。

```mermaid
sequenceDiagram
    participant C as Client
    participant WS as chat_room_ws
    participant R as Redis
    participant AS as AuthService
    participant RS as ChatRoomService
    participant DB as PostgreSQL

    C->>WS: WS connect room_id 可帶 password
    WS->>C: websocket.accept
    WS->>R: check_rate_limit bucket chat_ws_connect
    alt 超過限制
        WS-->>C: close 1013
    end
    WS->>AS: get_ws_current_user 讀 Cookie access_token
    AS->>R: JTI 黑名單與 permission epoch 檢查
    alt 未帶 Cookie 或 token 失效
        WS-->>C: close 1008
    end
    WS->>RS: authorize_and_join
    RS->>DB: 讀 room 與 member
    alt 房間不存在
        WS-->>C: close 1008
    else 非 privileged 且已封鎖
        WS-->>C: close 4001
    else 非公開房間且密碼錯誤次數已達門檻
        WS-->>C: close 4003
    else 非公開房間且密碼缺少或錯誤
        RS->>R: 該 (房間, 使用者) 失敗計數 +1 並重設 TTL
        WS-->>C: close 4002
    else 通過
        opt 尚無成員列
            RS->>DB: begin_nested 建立 ChatRoomMember
            RS->>DB: session.commit
            RS->>R: publish_event member_list_changed
        end
        WS->>RS: release_transaction 即 session.rollback
        Note over WS: 進入第 4 節連線迴圈
    end
```

- commit 由 `ChatRoomService.authorize_and_join` 負責，只在「第一次加入」時寫入並 commit；既有成員的握手為唯讀，之後由 `release_transaction()` 丟棄唯讀 transaction，避免 WS 長連線佔住 DB connection（程式註解標為 M-012）。
- 授權順序：`_get_room_or_raise` → privileged 判斷（admin 或 owner）→ 非 privileged 才檢查封鎖與密碼；privileged 略過封鎖與密碼。密碼驗證由 `_verify_room_password` 負責失敗節流（S17）：先讀 Redis `chat_room_pw_fail:{room_id}:{user_id}`，已達 5 次就直接拋 `ChatRoomPasswordLockedError`（不跑 bcrypt）；錯誤則計數 +1 並以 pipeline 重設 15 分鐘 TTL；成功則清除計數；Redis 不可用時 fail-closed（`RedisUnavailableError`，WS 以 1013 關閉）。密碼比對 `_password_matches`：密碼為空、雜湊為空、或 `verify_password_async` 拋 `AuthenticationError`（超過 bcrypt 上限）皆視為不符。
- 併發首次加入：兩條連線同時搶建立，`uq_chat_room_members_room_user` 擋下落敗方的 INSERT（`begin_nested` 內 `DatabaseError` 的 cause 為 `IntegrityError`）；落敗方重讀成員，若已被封鎖仍拋 `ChatRoomBannedError`（程式註解 Q-012）。
- 先 `accept()` 再驗證，是為了讓拒絕時能送自訂 close code（4001、4002、4003），這是 `chat_room_ws.py` 內的註解說法。
- close code 一覽：`1013` rate limit 或連線數上限、`1008` 認證失敗或房間不存在、`4001`（`CHAT_WS_CLOSE_BANNED`）被封鎖、`4002`（`CHAT_WS_CLOSE_PASSWORD_INCORRECT`）密碼錯誤、`4003`（`CHAT_WS_CLOSE_PASSWORD_LOCKED`）密碼錯誤次數過多暫時鎖定。
- 密碼放在 URL query 的風險與 nginx `no_query` log 處理，已記錄於 `known-design-decisions.md` §43，屬刻意接受。
- `ChatRoomBannedError`、`ChatRoomPasswordError`、`ChatRoomPasswordLockedError` 皆繼承 `AccessDeniedError`；錯誤碼 `CHAT_ROOM_BANNED`、`CHAT_ROOM_PASSWORD_INCORRECT`、`CHAT_ROOM_PASSWORD_LOCKED`。

## 4. WebSocket 連線迴圈與發送訊息
握手通過後進入 `_run_room_connection`；每個 text frame 由 `_handle_incoming_message` 處理，訊息建立唯一入口就是這裡（沒有 REST POST）。

```mermaid
sequenceDiagram
    participant C as Client
    participant WS as chat_room_ws
    participant R as Redis
    participant AS as AuthService
    participant MS as ChatMessageService
    participant DB as PostgreSQL

    WS->>WS: hub.can_connect 房間 200 與 IP 20 上限
    alt 超過上限
        WS-->>C: close 1013
    end
    WS->>R: _try_mark_online HINCRBY +1 EXPIRE 並發布 online_count_changed
    WS->>WS: create_task _watch_session
    WS->>WS: hub.connect channel ip websocket user_id
    WS-->>C: 單點送出 joined 事件

    loop 每個 frame
        C->>WS: text JSON content
        WS->>R: check_rate_limit bucket chat_message_send
        alt 超過限制
            WS-->>C: error 發言太快 連線保留
        end
        WS->>WS: ChatMessageCreate.model_validate_json
        alt 格式錯誤
            WS-->>C: error 訊息格式錯誤 連線保留
        end
        WS->>AS: assert_session_not_revoked
        WS->>MS: send_message
        MS->>DB: 驗證有效成員與 display_name 已設定
        MS->>DB: message_repo.create 並 session.commit
        MS->>R: publish_event message_created 至 chat room_id events
        opt frame 帶有 client_id
            WS-->>C: message_ack 帶 client_id 只回送出者
        end
        WS->>WS: _notify_offline_members 見第 8 節
        WS->>WS: release_transaction
    end
```

- commit 由 `ChatMessageService.send_message` 負責一次；publish 在 commit 之後，且推播對象包含發送者自己（走同一條 Pub/Sub 回到本連線）。
- rate limit 有兩個位置：連線建立前 `chat_ws_connect`（預設 10 次／60 秒，以 IP 計）、每個 frame 的 `chat_message_send`（預設 20 次／60 秒）；後者在 WS 內部直接呼叫 `check_rate_limit`，超限只回 `error` 事件不斷線。`check_rate_limit` 為 Redis 不可用時 fail-closed（`rate_limit.py` 檔頭說明）。
- `_send_message_or_close` 的錯誤對應：`AuthenticationError`／`TokenExpiredError` → close 1008；`AccessDeniedError`（例如已被封鎖、不是成員）→ close 4001；`NotFoundError`（房間已刪除或不存在）→ close 1001；`RedisUnavailableError` → `error` 事件；`BusinessError`（例如未設定暱稱「請先設定暱稱才能發言」）→ `error` 事件帶 `error.message`。
- 事件信封 `{event, data}`：`joined`、`error`、`message_ack` 只送給單一連線（不經 Redis）；`message_created`、`message_updated`、`message_deleted`、`member_list_changed`、`online_count_changed` 走 Redis Pub/Sub 廣播。
- 訊息內容 `ChatMessageCreate.content`：`min_length=1`、`max_length=1000`。
- 送出確認（S36）：`ChatMessageCreate.client_id` 為選填（1～36 字元，`[A-Za-z0-9_-]`，建議 UUID）。帶了就在訊息寫入成功後收到 `message_ack {client_id}`；`error` 事件（限流、格式錯誤、業務錯誤、Redis 不可用）也會帶回同一個 `client_id`，前端據此還原對應草稿。限流與格式錯誤發生在完整驗證之前，由 `_peek_client_id` 盡力取出，格式不符一律視為沒有。
- 閒置連線重驗：`_watch_session` 每 `CHAT_WS_SESSION_RECHECK_SECONDS`（60 秒）呼叫 `assert_session_not_revoked`，只用 Redis；失敗（`AuthenticationError`／`TokenExpiredError`）則 close 1008，Redis 暫時不可用（`RedisUnavailableError`）只記警告下輪重試。連線結束時 `finally` 取消該 task。

## 5. 訊息編輯與刪除（REST）
`PATCH /v1/chat/rooms/{room_id}/messages/{message_id}` 編輯、`DELETE /v1/chat/rooms/{room_id}/messages/{message_id}` 刪除；兩者都注入 `ChatMessageWriteRateLimitDep`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant MS as ChatMessageService
    participant DB as PostgreSQL
    participant R as Redis

    C->>EP: PATCH messages message_id
    EP->>R: rate limit bucket chat_message_write
    EP->>MS: update_message
    MS->>DB: 取 message 且 room_id 需相符
    alt 非本人
        MS-->>EP: AccessDeniedError
    end
    MS->>DB: _get_active_member_or_raise 被封鎖者擋下
    alt 超過 60 分鐘
        MS-->>EP: BusinessError
    end
    MS->>DB: update_instance content 並 commit
    MS->>R: publish_event message_updated 完整 ChatMessageRead

    C->>EP: DELETE messages message_id
    EP->>MS: delete_message
    MS->>DB: 取 room 與 message
    alt 非本人且非 privileged
        MS-->>EP: AccessDeniedError
    end
    opt 非 privileged 本人刪除
        MS->>DB: _get_active_member_or_raise
    end
    MS->>DB: message_repo.soft_delete 並 commit
    MS->>R: publish_event message_deleted ChatMessagePatch content null
```

- commit 由 `ChatMessageService` 負責，publish 在 commit 後。
- 編輯限制：僅作者、須為未封鎖成員、須在 `created_at` 起 `CHAT_MESSAGE_EDIT_WINDOW_MINUTES`（60 分鐘）內；刪除無時間限制，作者需為未封鎖成員，owner 或 admin 代刪不受成員狀態限制。
- 刪除為軟刪除，列表仍保留位置但 `content` 為 `null`、`is_deleted` 為 `true`。`soft_delete` 之後 message 物件已過期，`delete_message` 改用純量參數與 `now_utc()` 組 `ChatMessagePatch`（程式註解說明避免 `MissingGreenlet`）。
- `soft_delete` 回傳 `False` 拋 `NotFoundError`。
- 歷史列表 `GET .../messages` 沒有 rate limit dependency。

## 6. 在線名單（Presence）
在線資料放 Redis Hash `chat_room_online:{room_id}`：field 為 `user_id`、value 為該使用者在此房間的連線數；不是持久資料。

```mermaid
flowchart TD
    A[連線建立 hub.can_connect 通過] --> B[_try_mark_online]
    B --> C{HINCRBY +1 成功}
    C -- 失敗 --> D[記警告 marked_online false 仍繼續連線]
    C -- 成功 --> E[EXPIRE 24 小時滑動 TTL 並發布 online_count_changed]
    E --> F{後續失敗}
    F -- 被取消 --> G[shield 補償 HINCRBY -1 再往外拋]
    F -- 其他例外 --> H[記警告 仍視為已標記]
    E --> I[連線中]
    D --> I
    H --> I
    I --> J[連線結束 finally]
    J --> K{marked_online}
    K -- true --> L[_mark_offline HINCRBY -1 EXPIRE 發布 online_count_changed 不刪 field]
    K -- false --> M[不遞減 避免負值]
    L --> N[hub.disconnect]
    M --> N
    O[讀取端 _online_user_ids 與 get_online_user_ids] --> P[HGETALL 過濾 value 大於 0]
```

- Redis 用途：Hash 計數與滑動 TTL（`CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS` 為 24 小時，理由見 `known-design-decisions.md` §42）。
- 遞減到 0 以下刻意不刪 field（避免「遞減」與「刪除」之間同一使用者重新連線的競態）；因此讀取端一律 `HGETALL` 後過濾 value 大於 0，不可用 `HLEN`／`HKEYS`。
- 同一使用者多分頁各算一條連線，關掉其中一個不會被視為離線。
- 上線／下線標記失敗只記警告，不中斷連線，也不影響 `hub.disconnect(websocket)`（`finally` 內保證執行）。

## 7. Realtime 投遞：ChatRecipientGuard 投遞前重驗
每個 worker 啟動時（`lifespan.py` → `start_realtime_subscribers`）建立兩個 `RealtimeSubscriber`；chat 這一個 `psubscribe` 的 pattern 是 `chat:*:events`，並掛 `ChatRecipientGuard` 與 `revoked_close_code=CHAT_WS_CLOSE_BANNED`（4001）。Pub/Sub 與 `ConnectionManager` 通用機制見 `note.md`。

```mermaid
sequenceDiagram
    participant P as Publisher
    participant R as Redis
    participant SUB as RealtimeSubscriber
    participant CM as ConnectionManager
    participant G as ChatRecipientGuard
    participant DB as PostgreSQL
    participant W as WebSocket

    P->>R: publish chat room_id events
    R->>SUB: pmessage 每個 worker 各一份
    SUB->>SUB: _dispatch 解析 envelope
    alt event 為強制斷線保留事件
        SUB->>CM: disconnect_room 或 disconnect_user 見第 9 節
    else 一般事件
        SUB->>CM: broadcast_local channel raw recipient_guard
        CM->>G: 本 worker 該房間所有 user_id
        G->>G: 剔除過期快取 命中者直接放行
        opt 有未驗證的 user_id
            G->>DB: 獨立 AsyncSessionLocal 呼叫 list_active_user_ids
            G->>G: 有效者快取 5 秒 被封鎖者不快取
        end
        G-->>CM: 仍有權的 user_id 子集
        CM->>W: 有權者 send_text
        CM->>W: 無權者 close 4001 並 disconnect
    end
```

- `ChatRecipientGuard` 為每個 worker process 一份（在 `start_realtime_subscribers` 內以 `ChatRecipientGuard()` 建立），快取 `_verified_until` 只在記憶體。
- 快取策略：只快取「有效」結果 `CHAT_RECIPIENT_RECHECK_SECONDS`（5 秒），拒絕結果不快取、每次重查；使用獨立短命 Session，不佔用 WS 請求的連線。
- `list_active_user_ids` 條件：`banned_at IS NULL` 且 `ChatRoom.deleted_at IS NULL`，所以被刪除的房間也會被判為無效。
- 重驗本身拋例外時採 fail-closed：該則訊息不投遞，但不斷開連線（`ConnectionManager.broadcast_local`）。
- 此機制是踢人／刪房間 force-disconnect 屬 best-effort（通知遺失）時的後備。
- `send_text` 失敗的單一連線只從記憶體清單移除，不中斷整批。

## 8. 離線成員通知（NotifyOfflineMembersUseCase 與 Web Push）
每則訊息 `send_message` 成功後，由 WS 迴圈呼叫 `NotifyOfflineMembersUseCase.execute`；Web Push 與 WS 廣播是兩條獨立的路徑。

```mermaid
sequenceDiagram
    participant WS as chat_room_ws
    participant UC as NotifyOfflineMembersUseCase
    participant MR as ChatRoomMemberRepo
    participant RS as ChatRoomService
    participant R as Redis
    participant NS as NotificationService
    participant PS as Push Service

    WS->>UC: execute room_id sender_user_id display_name content
    UC->>MR: list_by_room 全部成員 未分頁
    UC->>RS: get_online_user_ids
    RS->>R: HGETALL chat_room_online
    UC->>UC: 篩選 未封鎖 非發送者 不在線
    alt 沒有目標
        UC-->>WS: return
    end
    UC->>UC: body 超過 80 字截斷加省略號
    UC->>NS: send_to_users target_user_ids payload url chat room_id
    NS->>NS: 缺 VAPID 金鑰拋 NotificationNotConfiguredError
    NS->>PS: asyncio.gather 各裝置併發送出
    opt 有裝置失敗或過期
        NS->>NS: 序列處理善後並在有過期時 session.commit
    end
    Note over WS: 任何例外由 _notify_offline_members 捕捉 只記警告
```

- `NotifyOfflineMembersUseCase` 本身純讀取加派送，不寫聊天室資料，不 commit；`NotificationService.send_to_users` 內部在有過期訂閱時自行 `session.commit()`。
- 例外處理：`_notify_offline_members`（`chat_room_ws.py`）以 `except Exception` 包住，只記 `聊天室離線推播發送失敗` 警告，不影響訊息已送出的結果。
- 已在線的成員已經收到 WS 廣播，不重複推播；判斷依據是第 6 節的在線 Hash，而非 `ConnectionManager`。
- 推播是在 WS 收訊迴圈內同步 `await`，會延後讀取下一個 frame；此為已記錄的延後項目，見 `known-design-decisions.md` §47。
- 使用者若未訂閱 Web Push，`list_by_user_ids` 就沒有裝置可送（細節在 notification feature，本文件未展開）。

## 9. 踢除成員（KickMemberUseCase）與強制斷線
`DELETE /v1/chat/rooms/{room_id}/members/{user_id}`。踢除是設定 `banned_at`（封鎖），不刪除成員列。

```mermaid
sequenceDiagram
    participant C as Owner
    participant EP as Endpoint
    participant UC as KickMemberUseCase
    participant UR as UserRepository
    participant RS as ChatRoomService
    participant DB as PostgreSQL
    participant R as Redis
    participant SUB as RealtimeSubscriber
    participant CM as ConnectionManager
    participant T as 被踢者 WebSocket

    C->>EP: DELETE members user_id
    EP->>UC: execute current_user room_id target_user_id
    UC->>UR: is_admin_by_id target
    UC->>RS: _kick_member_uncommitted target_is_admin
    RS->>DB: 讀 room 與 member
    alt 非 admin 且非 owner
        RS-->>UC: AccessDeniedError 僅房主可移除成員
    else 目標為 owner
        RS-->>UC: AccessDeniedError 無法移除房主
    else 目標為 admin
        RS-->>UC: AccessDeniedError 無法將管理員移出聊天室
    else 目標不是成員
        RS-->>UC: NotFoundError
    end
    RS->>DB: update_instance banned_at now_utc 並 flush
    UC->>DB: session.commit 唯一一次
    UC->>R: publish_force_disconnect user_id code 4001
    UC->>R: publish_event member_list_changed
    R->>SUB: 各 worker 收到
    SUB->>CM: disconnect_user channel user_id code 4001
    CM->>T: close 4001 並 disconnect
    EP-->>C: ResponseSchema None
```

- commit 由 `KickMemberUseCase` 負責一次；`ChatRoomService._kick_member_uncommitted` 只 flush 並回傳成員，符合 AGENTS.md 的「private `_..._uncommitted` 給 Use Case 組合」規則。
- 跨 feature 查詢（目標是否 admin）由 Use Case 用 `UserRepository.is_admin_by_id` 完成，再以 `target_is_admin` 傳給 Service。
- 強制斷線是 best-effort（Redis 發布失敗只記警告）；後備是第 7 節的 `ChatRecipientGuard`（下一則廣播投遞前重驗，資格不符即以 4001 關閉）與發言時的 `_get_active_member_or_raise`。
- 被踢者若重新連線，`authorize_and_join` 會因 `banned_at` 不為空拋 `ChatRoomBannedError`（close 4001），除非其為 privileged。
- 房間刪除的整房斷線走同一機制：`publish_force_disconnect` 不帶 `user_id`，`SUB` 呼叫 `disconnect_room`，code 為 `1001`。

## 10. 成員與連線狀態
成員狀態由 `ChatRoomMember` 是否存在與 `banned_at` 決定；狀態轉移來自 `authorize_and_join`、`_kick_member_uncommitted`、`unban_member`。

```mermaid
stateDiagram-v2
    [*] --> NoMember
    NoMember --> Active : 首次 WS 加入通過授權 建立成員列
    Active --> Banned : Owner 或 admin 踢除 設 banned_at
    Banned --> Active : Owner 或 admin unban 清空 banned_at
    Banned --> Banned : 重新連線 拋 ChatRoomBannedError close 4001
    Active --> Active : 設定或修改 display_name
    note right of Active
        未設定 display_name 時可連線與閱讀
        但發言會被 BusinessError 擋下
    end note
```

WS 連線生命週期：

```mermaid
stateDiagram-v2
    [*] --> Accepted : websocket.accept
    Accepted --> Closed : rate limit 1013 或認證失敗 1008
    Accepted --> Authorized : authorize_and_join 通過
    Accepted --> Closed : 房間不存在 1008 或封鎖 4001 或密碼錯 4002 或錯誤過多鎖定 4003
    Authorized --> Closed : hub.can_connect 失敗 1013
    Authorized --> Connected : mark_online 與 hub.connect 並送出 joined
    Connected --> Connected : 收到 frame 並處理
    Connected --> Closed : 撤銷重驗失敗 1008
    Connected --> Closed : 被踢 4001 或房間刪除 1001
    Connected --> Closed : 投遞前重驗不合格 4001
    Connected --> Closed : 用戶端斷線 WebSocketDisconnect
    Closed --> [*] : finally mark_offline 與 hub.disconnect
```

- `Owner` 與 `admin` 不受封鎖與密碼限制（`is_privileged`）；`_kick_member_uncommitted` 也禁止踢 owner 與 admin，因此 privileged 使用者不會進入 `Banned`（owner 的成員列仍會在首次連線時建立）。
- 圖中 `Closed` 的 `finally` 只有在進入 `_run_room_connection` 的 `try` 之後才會執行 `mark_offline`；握手階段就 close 的路徑尚未 `mark_online`。

## 觀察（非圖）
- `app/api/v1/endpoints/chat/chat_room_ws.py:173`、`:202`、`:242` 直接在 endpoint 檔案內操作 Redis（`hincrby`、`hgetall`）並組合在線名單，而 `AGENTS.md` 的 Endpoint 規則寫「Endpoints parse validated Pydantic input, apply dependencies, call one Service / Use Case, and wrap `ResponseSchema[T]`」；同檔 `chat_room_ws` 亦同時注入並呼叫 `ChatRoomService`、`ChatMessageService`、`NotifyOfflineMembersUseCase`（`:56`-`:66`）。同一份在線判斷邏輯另在 `app/features/chat/services/chat_room_service.py:366`（`get_online_user_ids`）與 `chat_room_ws.py:239`（`_online_user_ids`）各實作一次。
- `app/api/dependencies/guards/auth.py:65` 的 `get_ws_current_user` docstring 寫「由 handler 在 accept() 前手動呼叫」，實際呼叫在 `chat_room_ws.py:68` 的 `websocket.accept()` 之後（`:83`）。
- `app/core/realtime/registry.py:7-9` 由 `core` 層 import `app.features.chat.constants`、`app.features.chat.realtime_guard` 與 `app.features.note.constants`（core 依賴 feature）。
- `app/features/chat/repositories/chat_room_member_repo.py:163` 的 `list_by_room` 為未分頁查詢（docstring 註明只供離線推播使用），`AGENTS.md` 規定 List APIs paginate；此方法非直接 API，且每則訊息都會呼叫一次（`notify_offline_members_use_case.py:37`）。
- `app/use_cases/chat/kick_member_use_case.py:30` 由 Use Case 呼叫 `ChatRoomService._kick_member_uncommitted`（底線開頭方法，從 Service 類別外部呼叫）；`AGENTS.md` 對 private `_..._uncommitted` 有「Use Case 組合」的明文用法。
- `app/features/chat/services/chat_room_service.py:325` 的 `delete_room` 只軟刪除房間並發布斷線，未見對 `ChatRoomMember`、`ChatMessage` 的處理；`ChatRoomMember` 無 `SoftDeleteMixin`。
- `NotifyOfflineMembersUseCase` 內含 Redis 在線判斷（透過 `room_service.get_online_user_ids`）與跨 feature 的 notification 呼叫，位於 `app/use_cases/chat/notify_offline_members_use_case.py:37-38`，符合 Use Case 層規則；此項僅陳述其耦合方向。
- `known-design-decisions.md` §42 的 Location 寫 `_mark_online`／`_mark_offline`，程式現行函式名為 `_try_mark_online`／`_mark_offline`／`_try_mark_offline_if_needed`（`chat_room_ws.py:193`、`:167`、`:223`）；`app/features/chat/constants.py:16` 的 docstring 亦沿用 `_mark_online` 舊名。

## 待確認
- `ChatRoomListParams`、`ChatRoomMemberListParams` 的 `per_page` 上限與預設值：只讀了 `chat_room_schema.py` 前 60 行，未確認分頁參數細節。
- `UserRepository.is_admin_by_id` 的實作與 soft-delete 行為：只讀到呼叫端，未讀 `app/features/user/repositories/`。
- `RateLimitConfig` 在 `core/config.py` 的測試模式覆寫（`:262-269`）與預設值的完整載入路徑：僅確認欄位存在，未讀完整設定載入流程。
- `NotificationService._send_one` 與 `_handle_send_failure` 的完整行為、以及 `list_by_user_ids`：只讀到 `send_to_users` 與部分 `_send_one`，第 8 節的「善後」為依 `send_to_users` 內文摘述。
- `check_rate_limit` 在 WS 情境超限時實際拋出的例外型別（`RateLimitError` 由 `app.core.exceptions.types` 匯入）：只讀到函式開頭，未讀完整實作。
- `deploy/nginx/nginx.conf` 中 chat WS 的 `no_query` log 設定：僅由 `known-design-decisions.md` §43 與 grep 結果得知，未完整讀取。
- `ChatRoomDetailRead` 之外的 schema（`ChatRoomOnlineCountChanged`、`ChatRoomMemberListChanged`、`ChatRoomMemberRead`）欄位僅讀到使用處，未逐一核對。
- 前端在 `joined` 事件之後的行為（何時打 REST）：只依 `constants.py` 註解描述，未讀前端。
