# 第 5 層：橫切關注點

橫切關注點是「不屬於單一 feature、但每個請求或多個 feature 都會經過」的機制。這份文件是**總覽**，各 feature 的細節在 `features/` 底下對應的文件。

來源檔案：`app/api/dependencies/guards/auth.py`、`guards/permissions.py`、`guards/rate_limit.py`、`app/core/rate_limit.py`、`app/core/request_ip.py`、`app/core/exceptions/`（`base.py`、`handler.py`、`types.py`）、`app/core/realtime/`（`registry.py`、`publisher.py`、`subscriber.py`、`_constants.py`）、`app/core/setup/monitoring.py`、`app/features/auth/services/auth_service.py`、`permission_epoch_service.py`、`app/features/user/services/module_availability_service.py`、`app/use_cases/sync/`、`app/core/config.py`（`RateLimitConfig`）、`workers/image_toon/contract.py`、`app/features/image_transform/constants.py`。

## 1. 一個請求會經過哪些橫切機制

```mermaid
flowchart TB
    req["請求（Cloudflare → nginx）"]
    mw["Middleware<br/>CORS、no-cache header、（DEBUG_SQL 才有）SQL 計數"]
    ip["get_client_ip<br/>TRUST_CLOUDFLARE_IP=true 才讀 CF-Connecting-IP"]
    rl["Rate limit dependency<br/>Redis sliding window（僅掛在特定路由）"]
    auth["CurrentUser<br/>Cookie → JWT → JTI 黑名單 → permission epoch"]
    mod["require_module / CurrentSuperUser<br/>模組授權、全域停用、管理員"]
    val["Pydantic 驗證<br/>失敗 → 422 VALIDATION_ERROR"]
    biz["Service / Use Case<br/>業務邏輯、commit"]
    pub["publish_event（選用）<br/>commit 後才廣播，盡力而為"]
    ok["ResponseSchema 成功回應"]
    exc["例外處理器<br/>AppExceptionError → 對應 HTTP 狀態<br/>其他例外 → 500 並送 Sentry"]

    req --> mw --> rl --> auth --> mod --> val --> biz
    ip -.-> rl
    biz --> pub --> ok
    biz --> ok
    rl -. RateLimitError .-> exc
    auth -. TokenExpiredError / RedisUnavailableError .-> exc
    mod -. AccessDeniedError / ModuleUnavailableError .-> exc
    biz -. 業務例外 .-> exc
```

- 並非每條路由都有 rate limit；只有 `guards/rate_limit.py` 宣告過的路由才有（見第 4 節清單）。
- 依賴的執行順序取決於 endpoint 參數與 router 層級 `dependencies=` 的宣告順序；圖是常見情況，不代表每個 endpoint 都完全一樣。

## 2. 認證與撤銷

### 2.1 一般 HTTP 請求

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant G as AccessTokenCookie
    participant A as AuthService
    participant T as TokenService
    participant R as Redis
    participant E as PermissionEpochService

    C->>G: 請求（帶 Cookie）
    alt 有 access_token
        G-->>A: token
    else 沒有 access_token 但有 refresh_token
        G-->>C: TokenExpiredError（憑證已過期，前端應刷新）
    else 兩個 Cookie 都沒有
        G-->>C: AuthenticationError（未提供認證 Cookie）
    end
    A->>T: decode_access_token
    T-->>A: uid、sub、jti、perm_epoch、role、modules
    A->>R: EXISTS token_blacklist:{jti}
    alt 已在黑名單
        A-->>C: TokenExpiredError（憑證已失效）
    end
    A->>E: get_current_for_validation(user_id)
    E-->>A: 目前 epoch（Redis 命中，未命中時 Cache-Aside 回填）
    alt token 的 perm_epoch 小於目前 epoch
        A-->>C: TokenExpiredError（權限已變更，請重新換證）
    end
    A-->>C: TokenUser（不查 DB 的輕量物件）
    Note over A,R: 任何 RedisError 都轉成 RedisUnavailableError（503，fail-closed）
```

重點：

- **只接受 Cookie**，不接受 `Authorization` header（ADR-0004）。
- **兩層撤銷**：JTI 黑名單只作廢「單張」token（登出、refresh 輪轉）；permission epoch 作廢「該使用者所有舊 epoch」的 token（管理員變更權限）。
- `TokenUser` 的 `role_name`、`active_modules` 直接來自 token 內容，所以權限變更要靠 epoch 讓舊 token 失效，而不是每次查 DB。
- 完整的登入、刷新、登出流程見 `features/auth.md`；epoch 的 bump 與預發布見 `features/user.md`。

### 2.2 WebSocket

WebSocket 不能用 `Depends()` 注入 `Request`，所以另有 `get_ws_current_user`：從 `websocket.cookies` 取 `access_token`，實際驗證重用同一個 `AuthService.get_current_user`。

長連線在握手後，每次寫入前會呼叫 `assert_session_not_revoked`，重驗 JTI 黑名單與 epoch，**刻意不檢查 `exp`**，所以 token 自然到期不會中斷進行中的連線，但登出或權限變更會立即生效（ADR-0001）。

## 3. 授權

```mermaid
flowchart TD
    start["require_module(*codes)"] --> adm{"current_user.is_admin？"}
    adm -- 是 --> pass["放行（管理員免檢）"]
    adm -- 否 --> own{"每個 code 都在<br/>active_modules？"}
    own -- 否 --> deny["AccessDeniedError 403<br/>您沒有 … 模組的權限"]
    own -- 是 --> av["availability.ensure_available(codes)<br/>Redis SMEMBERS system_modules:disabled"]
    av --> dis{"任一模組被全域停用？"}
    dis -- 是 --> mu["ModuleUnavailableError 503"]
    dis -- 否 --> pass2["放行"]
    av -. RedisError .-> ru["RedisUnavailableError 503"]
```

- **授權檢查在前**：未授權者一律 403，不會透露模組是否維護中。
- `CurrentSuperUser` 只檢查 `is_admin`；`/admin/` 路由必須用它保護（`AGENTS.md`）。
- 停用集合的資料來源是 DB 的 `SystemModule.is_active`；啟動時由 `sync_module_availability` 重建，Admin 更新時由 `UpdateSystemModuleUseCase` 同步（見 `00-system-context.md` 的啟動順序與 `features/user.md`）。

## 4. 限流（Rate Limit）

```mermaid
sequenceDiagram
    autonumber
    participant D as RateLimitDep
    participant C as check_rate_limit
    participant IP as get_client_ip
    participant R as Redis

    D->>C: times、seconds、bucket
    C->>IP: 解析客戶端 IP
    C->>C: key = rate_limit:{bucket 或 request path}:{ip}
    C->>R: pipeline（交易）
    Note right of R: ZREMRANGEBYSCORE 清窗口外<br/>ZADD 本次（member 附 uuid4）<br/>ZCARD 取數量<br/>EXPIRE seconds+1
    R-->>C: 窗口內請求數
    alt Redis 例外
        C-->>D: RateLimitError 429（fail-closed）
    else 數量大於 times
        C-->>D: RateLimitError 429
    else
        C-->>D: 放行
    end
```

- **演算法**：Redis Sorted Set 的滑動窗口，score 是時間戳，member 加 `uuid4` 避免同一個時間點的請求互相覆寫。
- **bucket**：多條路由可共用同一個 bucket（例如 `comment_write`），省略時用 request path。
- **IP 來源**：預設用連線的 `client.host`；`TRUST_CLOUDFLARE_IP=true` 才信任 `CF-Connecting-IP`，避免攻擊者偽造 header 繞過限流。
- **Fail-closed**：Redis 出錯時拒絕請求。

預設額度（`RateLimitConfig`，可由環境變數覆寫）：

| 依賴 | 次數 / 秒數 | 備註 |
|---|---|---|
| `LoginRateLimitDep` | 10 / 60 | |
| `RegisterRateLimitDep` | 5 / 60 | |
| `ResendVerificationRateLimitDep` | 3 / 60 | |
| `CompleteRegistrationRateLimitDep` | 10 / 60 | bucket `complete_registration` |
| `GoogleOAuthLoginRateLimitDep`、`GoogleOAuthCallbackRateLimitDep` | 各 10 / 60 | |
| `DietLogBatchRateLimitDep` | 30 / 60 | |
| `WorkoutWriteRateLimitDep` | 30 / 60 | bucket `workout_write` |
| `PublicNoteReadRateLimitDep` | 60 / 60 | bucket `public_note_read` |
| `FinanceBudgetWriteRateLimitDep` | 30 / 60 | bucket `finance_budget_write` |
| `CommentWriteRateLimitDep` | 10 / 60 | bucket `comment_write` |
| `ChatRoomCreateRateLimitDep` | 10 / 60 | bucket `chat_room_create` |
| `ChatMessageWriteRateLimitDep` | 20 / 60 | bucket `chat_message_write` |
| `AdminTestEmailRateLimitDep` | 5 / 60 | bucket `admin_test_email` |
| `DateInviteGuestRateLimitDep` | 60 / 60 | bucket `date_invite_guest` |
| `ImageTransformCreateRateLimitDep` | 20 / 3600 | bucket `image_transform_create`；另有 pending 上限由 Service 檢查 |

另外 `RateLimitConfig` 還定義了 `note_comments_ws_connect_*`、`chat_ws_connect_*`、`chat_message_send_*`，供 WebSocket 路徑使用。

## 5. 例外處理

### 5.1 例外階層

```mermaid
flowchart LR
    base["AppExceptionError<br/>預設 400，含 status_code、code、message、data"]

    base --> auth["AuthenticationError 401 AUTH_FAILED"]
    auth --> te["TokenExpiredError"]
    auth --> ti["TokenInvalidError"]

    base --> ad["AccessDeniedError 403 AUTH_ACCESS_DENIED"]
    ad --> crb["ChatRoomBannedError"]
    ad --> crp["ChatRoomPasswordError"]

    base --> nf["NotFoundError 404 RES_NOT_FOUND"]

    base --> cf["ConflictError 409 RES_CONFLICT"]
    cf --> uc["UserConflictError"]
    cf --> fa["FinanceAccountArchivedError"]

    base --> be["BusinessError 400 BIZ_RULE_VIOLATION"]
    be --> nn["NotificationNotConfiguredError"]
    be --> pw["PasswordTooLongError"]
    be --> tv["TurnstileVerificationError"]

    base --> vd["ValidationDocError 422 VALIDATION_ERROR"]
    base --> rl["RateLimitError 429 RATE_LIMIT_EXCEEDED"]

    base --> db["DatabaseError 500 DB_ERROR"]
    base --> rm["RoleMissingError 500 SYS_ROLE_MISSING"]
    base --> es["ExternalServiceError 500 SYS_EXTERNAL_SERVICE_ERROR"]
    es --> em["EmailSendError"]

    base --> su["ServiceUnavailableError 503 SYS_UNAVAILABLE"]
    su --> go["GoogleOAuthUnavailableError"]
    su --> tu["TurnstileUnavailableError"]
    su --> ru["RedisUnavailableError"]
    su --> mu["ModuleUnavailableError"]
    su --> fs["FileStorageError"]
    su --> lr["LogoutRevocationError"]
    su --> ep["EpochSyncError"]
```

### 5.2 處理流程

```mermaid
sequenceDiagram
    autonumber
    participant X as Service 或 Endpoint
    participant H as 例外處理器
    participant L as loguru
    participant S as Sentry
    participant C as Client

    X-->>H: 拋出例外
    alt AppExceptionError
        H->>L: status 500 以上記 ERROR，其餘記 WARNING
        H-->>C: ResponseSchema(result=false, code, message, data) 與對應 HTTP 狀態
    else RequestValidationError 或 pydantic ValidationError
        H->>L: WARNING
        H-->>C: 422 VALIDATION_ERROR，message 列出欄位與原因
    else 其他未預期例外
        H->>S: capture_exception
        H->>L: ERROR，只記檔名、行號、函式名，不記例外訊息與 locals
        H-->>C: 500 INTERNAL_SERVER_ERROR（development 才附例外細節）
    end
```

- 所有錯誤都用同一個回應信封 `ResponseSchema`，前端只要解析一種格式。
- **401 與 503 的意義不同**：`TokenExpiredError` 是「請刷新或重新登入」，`RedisUnavailableError` 是「服務暫時不可用」，前端不應把兩者都當成登出。
- 專案規則要求「不吞例外、不回傳 `None` 代表失敗」，所以失敗一律走這條路徑。

## 6. Fail-closed 與 Fail-open 對照

Redis 出問題時，各機制的行為並不一致，這是刻意的取捨：

| 機制 | Redis 失敗時 | 結果 |
|---|---|---|
| Token 驗證（黑名單與 epoch） | 拒絕 | `RedisUnavailableError` 503（fail-closed） |
| 模組全域停用檢查 | 拒絕 | `RedisUnavailableError` 503（fail-closed） |
| Rate limit | 拒絕 | `RateLimitError` **429**（fail-closed，但狀態碼是 429 而非 503） |
| 即時推播 `publish_event` | 略過 | 只記 WARNING，業務寫入仍成功（fail-open） |
| 強制斷線 `publish_force_disconnect` | 略過 | 只記 WARNING（fail-open） |
| 登出寫入黑名單 | 重試後失敗 | `LogoutRevocationError` 503，不清 Cookie（見 `features/auth.md`） |

原則：**安全相關（誰能進來）寧可拒絕，通知相關（即時推播）寧可漏掉**，因為資料庫才是真相來源。

## 7. 即時推播（WebSocket 加 Redis Pub/Sub）

```mermaid
flowchart LR
    subgraph writer["寫入端（任一 worker）"]
        rest["REST endpoint<br/>CommentUseCase、聊天 Service"]
        db[("PostgreSQL<br/>先 commit")]
        pub["publish_event<br/>publish_force_disconnect"]
    end

    redis[("Redis Pub/Sub<br/>note:{id}:comments<br/>chat:{room_id}:events")]

    subgraph w1["worker 1"]
        s1["RealtimeSubscriber<br/>psubscribe note:*:comments"]
        s1b["RealtimeSubscriber<br/>psubscribe chat:*:events<br/>＋ ChatRecipientGuard"]
        cm1["ConnectionManager（記憶體）"]
        ws1["WebSocket 連線"]
    end

    subgraph w2["worker 2 至 4"]
        s2["各自一份 Subscriber 與 ConnectionManager"]
        ws2["WebSocket 連線"]
    end

    rest --> db
    db -->|commit 成功後| pub
    pub --> redis
    redis --> s1 --> cm1 --> ws1
    redis --> s1b --> cm1
    redis --> s2 --> ws2
```

- **為什麼需要 Redis**：`ConnectionManager` 只存在單一 worker 的記憶體裡；backend 跑 4 個 uvicorn worker，所以 A worker 收到的事件要靠 Pub/Sub 廣播給每個 worker，各自再推給自己手上的連線。
- **兩個 Subscriber 實例**：一個訂閱 note 留言，一個訂閱 chat；由 `lifespan` 依 `registry.py` 建立，新增訂閱者只要改 `registry.py`。
- **事件信封**：`{event, data}`。強制斷線用保留事件名 `__realtime_force_disconnect__`，`RealtimeSubscriber._dispatch` 靠這個名稱分流，不會被當成一般訊息轉給前端；`user_id` 為 `None` 代表斷開整個 room，否則只斷開該使用者。
- **投遞前重驗**：chat 的 Subscriber 帶 `ChatRecipientGuard`，投遞前重驗成員資格，所以斷線通知遺失時，被踢的人仍不會繼續收到訊息（見 `features/chat.md`）。
- **自動重連**：Subscriber 的 supervisor 迴圈遇到中斷會等 3 秒重連；連續失敗滿 3 次才升級成 `logger.exception`（會進 Sentry），避免每次發版換網路都送無害的告警；穩定運作超過 30 秒後才中斷，失敗計數歸零。
- 詳細流程見 `features/note.md`（留言）與 `features/chat.md`（聊天室）。

## 8. 圖片轉換（API 與背景 worker）

```mermaid
flowchart LR
    user["使用者<br/>POST /v1/image-transforms"]
    api["API<br/>ImageTransformService"]
    db[("PostgreSQL<br/>Job 資料")]
    up[["uploads"]]

    subgraph redis["Redis"]
        js["jobs:image_toon<br/>任務 Stream"]
        rs["jobs:image_toon:results<br/>結果 Stream"]
        dl["jobs:image_toon:dead<br/>死信 Stream"]
        inv["image_toon:models<br/>模型盤點"]
    end

    worker["image_toon worker<br/>（獨立容器，只連 Redis）"]
    cons["ImageTransformResultConsumer<br/>（API 端背景迴圈）"]

    user --> api
    api --> db
    api --> up
    api -->|commit 後 XADD| js
    js -->|XREADGROUP| worker
    worker -->|讀原圖、寫結果圖| up
    worker -->|XADD 結果| rs
    worker -. 無法解析的訊息 .-> dl
    worker -->|寫入| inv
    rs -->|XREADGROUP，consumer group fatkai_api_image_toon_results| cons
    cons -->|驗證檔名與檔頭後回寫| db
    api -->|讀取模型盤點| inv
```

- API 與 worker **只透過 Redis Stream 溝通**，沒有直接呼叫；worker 不給 DB 密碼與 JWT secret（見 `00-system-context.md`）。
- 逾時處理、狀態機、重送與死信細節見 `features/image_transform.md`。

## 9. 離線同步（PWA 增量同步）

用戶端是 PWA，可離線寫入，所以有兩個配套機制：

- **寫入冪等**：離線寫入的 model 帶 `client_uuid`（`SyncUUIDMixin`，唯一且有索引），由客戶端在建立時產生，重送時伺服器用它判斷是否已建立過。
- **增量拉取**：各模組有 `GET .../sync` 端點依 `updated_at` 拉取異動；**軟刪除也會更新 `updated_at`**，這樣離線期間被刪除的資料才追得到。

```mermaid
sequenceDiagram
    autonumber
    participant P as PWA
    participant S as GET /v1/sync/status
    participant U as GetSyncStatusUseCase
    participant R as 各模組 Repository
    participant M as 模組 /sync 端點

    P->>S: 帶 Cookie 詢問各模組檢查點
    S->>U: execute(user_id, active_modules)
    loop 使用者已開通且支援同步的模組
        U->>R: get_latest_updated_at(user_id)
        R-->>U: 該模組最新 updated_at（含軟刪除）
    end
    U-->>P: 各模組 latest_updated_at
    alt 檢查點比本地新
        P->>M: GET /sync（依 updated_at 增量拉取）
        M-->>P: 新增、修改、軟刪除的資料
    end
    P->>P: 離線期間的寫入以 client_uuid 重送，伺服器冪等處理
```

- **支援同步的模組**：`BODY_METRIC`、`FOOD_LIB`、`EXERCISE_LIB`、`DIET_LOG`、`WORKOUT_LOG`、`FINANCE`；Note 與 Files 目前沒有 `/sync` 端點，刻意不列入。
- **Finance 特殊**：一個 module code 底下有 5 張資料表，所以回傳 `sub_items`（account、category、budget、goal、transaction）各自的檢查點。
- **檢查點端點**是 `GET /v1/sync/status`；下面是帶有各自 `/sync` 拉取端點的路由（我用 grep 找到的）：nutrition（food_item、diet_log）、finance（categories、accounts、budgets、transactions、goals）、fitness（exercise、workout）、health（body_metric）、life_calculator（people、goals）。`life_calculator` 有 `/sync` 端點，但不在 `GetSyncStatusUseCase` 的檢查點清單內。

## 10. 日誌與監控

```mermaid
flowchart LR
    app["應用程式 logger（loguru）"]
    std["標準庫 logging<br/>uvicorn、SQLAlchemy 等"]
    ih["InterceptHandler<br/>全部轉給 loguru"]
    out["stdout<br/>development DEBUG，其他 INFO"]
    sentry["Sentry<br/>僅 production 且設定 DSN"]
    bs["before_send<br/>DB 事件移除參數、request、locals"]
    noisy["httpx、httpcore、authlib、urllib3、redis<br/>降為 WARNING"]

    app --> out
    std --> ih --> app
    noisy -.-> std
    app --> sentry
    sentry --> bs
```

- 所有標準庫與 uvicorn 日誌都被攔截轉給 loguru，格式一致。
- Sentry 只在 `production` 且有 DSN 時啟用；`before_send` 與 `before_send_log` 會偵測 SQLAlchemy 錯誤或含 `[sql:`、`[parameters:` 等標記的內容，改成固定訊息並移除 `request`、`breadcrumbs`、`extra`、`user` 等欄位，避免 SQL 參數與個資外送。
- 未預期例外的日誌只記檔名、行號與函式名，不記例外訊息與 frame locals。

## 觀察（非圖）

以下只陳述我讀程式碼時看到的事實，是否需要處理由你判斷：

- `app/core/config.py` 的 `RateLimitConfig` docstring 寫「fastapi-limiter 用」，但實際的限流是 `app/core/rate_limit.py` 自己實作的滑動窗口。
- `app/core/realtime/registry.py:7-9` 直接 import `app.features.chat` 與 `app.features.note` 的 constants 與 `ChatRecipientGuard`，屬於 `core` 依賴業務層。
- Rate limit 在 Redis 失敗時回 429，Token 驗證與模組檢查在 Redis 失敗時回 503，狀態碼不一致（前者是限流語意，後者是服務不可用語意）。
- Result Stream 與死信 Stream 在 worker 端 `XADD` 時沒有 `maxlen`，`app` 與 `workers` 內也沒有 `XTRIM`／`XDEL`（Job Stream 在 API 端有 `maxlen`）。
- `AGENTS.md` 的基礎設施清單提到 Redis 用於 OTP，但我在 `app/` 內沒有找到 OTP 相關的 Redis 使用（只有 `app/database/redis.py` 的註解提到「跟 rate limit、token 黑名單、OTP 等共用同一個連線池」，沒有實際的 OTP 程式碼）。

## 待確認

- 依賴執行順序（rate limit、認證、模組檢查誰先）依各 endpoint 而定，第 1 節的流程圖是通用示意，沒有逐條路由核對。
- WebSocket 端點實際套用哪些 rate limit 與在哪個階段，請看 `features/chat.md` 與 `features/note.md`；這裡只列了設定。
- `permission_epoch` 的 bump 與預發布細節我只讀了 `PermissionEpochService`（Lua 取最大值、預發布 TTL 60 秒），呼叫端 `AdminPermissionChangeUseCase` 的邏輯依 `features/user.md` 的描述，我沒有重讀。
- `get_client_ip` 在 `TRUST_CLOUDFLARE_IP=false` 時取 `connection.client.host`，在 nginx 之後這會是 nginx 容器 IP 還是原始 IP，取決於 uvicorn 的 `--proxy-headers` 與 `--forwarded-allow-ips` 設定（entrypoint 有設定），我沒有實測。
