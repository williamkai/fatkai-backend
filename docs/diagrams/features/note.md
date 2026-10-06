# note 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`
- `app/api/v1/endpoints/note/__init__.py`、`app/api/v1/endpoints/note/note.py`、`app/api/v1/endpoints/note/note_comment.py`、`app/api/v1/endpoints/note/note_comment_ws.py`、`app/api/v1/endpoints/note/note_public.py`
- `app/api/v1/endpoints/admin/note.py`、`app/api/v1/endpoints/admin/__init__.py`（僅讀路由掛載與 router-level 依賴）
- `app/features/note/constants.py`
- `app/features/note/models/note.py`、`app/features/note/models/comment.py`、`app/features/note/models/note_file_attachment.py`
- `app/features/note/repositories/note_repo.py`、`app/features/note/repositories/comment_repo.py`、`app/features/note/repositories/note_file_attachment_repo.py`
- `app/features/note/services/note_service.py`、`app/features/note/services/comment_service.py`
- `app/features/note/schemas/note_schema.py`、`app/features/note/schemas/comment_schema.py`
- `app/features/note/utils/file_urls.py`
- `app/use_cases/note/comment_use_case.py`、`app/use_cases/note/public_note_use_case.py`、`app/use_cases/note/schemas.py`
- `app/features/file/services/file_service.py`（`get_owned_files_by_urls_for_update`）、`app/features/file/repositories/file_resource_repo.py`（`get_by_user_and_urls_for_update`）
- `app/core/realtime/connection_manager.py`、`app/core/realtime/publisher.py`、`app/core/realtime/subscriber.py`、`app/core/realtime/registry.py`、`app/core/realtime/_constants.py`
- `app/core/rate_limit.py`、`app/api/dependencies/guards/rate_limit.py`、`app/api/dependencies/guards/permissions.py`
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`、`app/api/dependencies/providers/core.py`
- `app/shared/constants.py`（`NoteVisibility`）

## 概觀
- note feature 負責個人筆記（含 tags、圖片附件關聯、visibility 與公開審核）以及公開筆記下的留言（Comment）與即時推播。
- 對外服務：PostgreSQL（notes、comments、note_file_attachments）、Redis；本流程未讀到 Resend、Turnstile 等外部服務被 note 使用。
- Redis 用途：rate limit（sliding window，key 為 `rate_limit:{bucket}:{ip}`）、留言即時推播的 Pub/Sub 頻道 `note:{note_id}:comments`、模組全域開關檢查（`require_module` 內的 `ModuleAvailabilityService`）。
- 跨 feature 讀取（作者暱稱、留言者公開識別）一律在 `app/use_cases/note/` 聚合，`NoteService`／`CommentService` 只注入 note 自己的 repository，外加 `FileService`。
- 私人筆記 API 掛 `require_module(ModuleCode.NOTE)`；公開瀏覽、留言讀取、WebSocket 不需登入。

## 1. 建立／更新筆記
`POST /v1/notes/` 建立、`PATCH /v1/notes/{note_id}` 更新（router 掛 `require_module(ModuleCode.NOTE)`，兩者都注入 `CurrentUser`）。Service 內部一次 `commit()`，commit 前先重新讀取並組好 `NoteRead`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant NS as NoteService
    participant NR as NoteRepository
    participant FS as FileService
    participant AR as AttachmentRepo
    participant DB as PostgreSQL

    C->>EP: POST notes 或 PATCH notes/id
    EP->>NS: create_note 或 update_note
    Note over NS: PATCH 先 get_by_id 並比對 user_id<br/>不符拋 AccessDeniedError
    NS->>NS: _resolve_note_visibility 決定最終 visibility
    NS->>NR: create 或 update 寫入 title content tags visibility
    NR->>DB: INSERT 或 UPDATE 並 flush
    opt 建立時 或 PATCH 有帶 content
        NS->>NS: _extract_image_urls 依首次出現順序去重
        NS->>FS: get_owned_files_by_urls_for_update
        FS->>DB: SELECT FOR UPDATE 限本人 purpose 為 attachment
        NS->>AR: list_by_note_id
        NS->>AR: delete_by_note_id_and_file_ids 移除已不引用者
        NS->>AR: save_changes 新增或調整 sort_order
    end
    NS->>NR: get_by_id 重新載入含 images
    NS->>NS: NoteRead.model_validate
    NS->>DB: session.commit 唯一一次
    alt PATCH 且原本 public 現在不是 public
        NS->>NS: _close_comment_room
        Note over NS: publish_force_disconnect code 1008<br/>詳見第 4 節
    end
    NS-->>EP: NoteRead
    EP-->>C: ResponseSchema NoteRead
```

- commit 由 `NoteService` 負責，Repository 只 flush；此路徑沒有 Use Case。
- `NoteCreate.visibility` 與 `NoteUpdate.visibility` 的型別是 `Literal["private", "public"]`，API 無法直接送出 `profile`、`pending`、`rejected`。
- `_resolve_note_visibility`：請求非 `public` 時原樣採用；請求 `public` 時，admin 或目前已是 `public` 者得到 `public`，其餘得到 `pending`。
- 附件只納入「筆記擁有者上傳、purpose 為 attachment」的本站檔案（`get_by_user_and_urls_for_update` 會 `with_for_update` 鎖列，並排除 library 資產）；URL 由 `_NOTE_FILE_URL_PATTERN`（`{API_V1_STR}/files/public/...`）從 content 解析。
- 單篇唯一檔案 URL 上限 `NOTE_ATTACHMENT_MAX_ITEMS = 100`，由 schema 的 `ensure_note_attachment_limit` 驗證；`NoteFileAttachment` 有 `(note_id, file_resource_id)` 唯一約束。
- `_sync_file_ids` 以「目前狀態」同步：多的刪、少的新增、順序變動則更新 `sort_order`；PATCH 沒帶 `content` 時不動附件。
- `DELETE /v1/notes/{note_id}`：`soft_delete` 後 `_sync_file_ids(file_ids=[])` 解除附件綁定、commit；原本 `public` 則發布強制斷線。圖片檔案本身不刪。
- 私人讀取：`GET /v1/notes/{note_id}` 以 `note.user_id != current_user.user_id` 判斷擁有者；`GET /v1/notes/` 列表僅查本人筆記，並以有界 excerpt 產生摘要。

## 2. 筆記可見性狀態
資料來源：`NoteService._resolve_note_visibility`、`approve_note`、`reject_note`、`take_down_note`、`_transition_visibility`，以及 `app/api/v1/endpoints/admin/note.py`。`profile` 為預留值，程式中未讀到任何轉入或轉出它的邏輯。

```mermaid
stateDiagram-v2
    [*] --> private : 建立 請求 private
    [*] --> pending : 建立 非 admin 請求 public
    [*] --> public : 建立 admin 請求 public

    private --> pending : 作者 PATCH public 非 admin
    rejected --> pending : 作者 PATCH public 非 admin 重新送審
    pending --> pending : 作者再次 PATCH public
    private --> public : admin 作者 PATCH public
    pending --> public : Admin approve
    pending --> rejected : Admin reject
    public --> private : Admin takedown
    public --> public : 作者編輯內容或再送 public 不重審

    pending --> private : 作者 PATCH private
    rejected --> private : 作者 PATCH private
    public --> private : 作者 PATCH private
    private --> [*] : 軟刪除
    public --> [*] : 軟刪除
    pending --> [*] : 軟刪除
    rejected --> [*] : 軟刪除
```

- Admin 轉移端點（均掛在 `admin_router`，router-level 依賴 `get_current_superuser`）：`PATCH /v1/admin/notes/{note_id}/approve`、`/reject`、`/takedown`；路徑前綴依 `admin_router` 掛載推得，未逐層確認完整前綴（見待確認）。
- `_transition_visibility` 先讀取區分 404 與狀態不符，再用 `NoteRepository.transition_visibility` 以條件式 UPDATE（WHERE 含 `visibility == expected` 與 `deleted_at IS NULL`）原子轉移，避免覆寫較新的狀態；不符拋 `BusinessError`。commit 由 `NoteService` 負責。
- `take_down_note` 在 commit 後呼叫 `_close_comment_room`，關閉該筆記的留言 WS room。
- 作者從 `public` 改回 `private` 時，`update_note` 於 commit 後同樣呼叫 `_close_comment_room`。
- Admin 審核佇列 `list_pending_notes` 依 `created_at` 由舊到新；`get_pending_note_for_review` 只開放 `pending`，不讓 Admin 讀他人私人筆記。
- 圖中「作者 PATCH private」對 `pending`、`rejected`、`public` 的轉換，是依 `_resolve_note_visibility` 的「請求非 public 則原樣採用」推得，程式無額外狀態檢查。

## 3. 公開筆記瀏覽（未登入）
`GET /v1/notes/public/`（列表，支援 keyword、tag、page、per_page）與 `GET /v1/notes/public/{note_id}`（詳情）。整個 `note_public` 檔案不注入 `CurrentUser`。

```mermaid
sequenceDiagram
    participant C as Guest
    participant RL as RateLimitDep
    participant EP as Endpoint
    participant UC as PublicNoteUseCase
    participant NR as NoteRepository
    participant UR as UserRepository
    participant R as Redis

    C->>EP: GET notes/public
    EP->>RL: PublicNoteReadRateLimitDep
    RL->>R: sliding window bucket public_note_read
    alt 超限或 Redis 失敗
        R-->>RL: 超過次數 或 例外
        RL-->>C: RateLimitError
    end
    EP->>UC: list_public_notes 或 get_public_note_by_id
    UC->>NR: list_public_notes 或 get_public_by_id
    NR-->>UC: 有界 excerpt 投影 或 Note 含 images
    UC->>UR: map_nicknames_by_user_ids 批次取得暱稱
    UC->>UC: build_note_content_summary 產生摘要與封面圖
    UC-->>EP: NotePublicListRead 或 NotePublicRead
    EP-->>C: PageResponseSchema 或 ResponseSchema
```

- Rate limit：`PublicNoteReadRateLimitDep` 預設 `public_note_read_times = 60`、`public_note_read_seconds = 60`（`app/core/config.py`），以來源 IP 分桶；`check_rate_limit` 為 fail-closed，Redis 操作失敗時同樣拋 `RateLimitError`。
- `PublicNoteUseCase` 聚合：Note（僅 `visibility == public` 且未軟刪除）加上 `UserRepository.map_nicknames_by_user_ids` 的作者暱稱；列表用有界 content excerpt 產生 `content_preview` 與 `cover_image_url`，詳情帶完整 `content` 與 `images`（僅 `url`、`file_type`，不含原始檔名）。
- 公開 API 不回傳作者帳號，只有 `author_nickname`（未設定為 null）。
- 排序：`updated_at` 倒序，再 `id` 倒序；`per_page` 上限 100。
- 同一個 `PublicNoteUseCase` 也供 Admin 使用（`list_pending_notes`、`list_public_notes_for_admin`、`get_pending_note_for_review`），回傳形狀含 `user_id`。
- 非公開、不存在或已刪除一律拋 `NotFoundError`（不區分原因）。

## 4. 留言與即時推播
分兩張圖：4a 為 REST 寫入到 Redis 發布，4b 為訂閱端與 WebSocket 連線。

### 4a. 新增留言並發布事件
`POST /v1/notes/{note_id}/comments`（需登入，`CommentWriteRateLimitDep`）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as CommentUseCase
    participant CS as CommentService
    participant DB as PostgreSQL
    participant UR as UserRepository
    participant R as Redis

    C->>EP: POST notes/id/comments
    EP->>EP: CurrentUser 與 CommentWriteRateLimitDep
    EP->>UC: create_comment
    UC->>DB: _ensure_commentable_note 用 get_public_by_id
    Note over UC: 非 public 或不存在拋 NotFoundError
    UC->>CS: create_comment_uncommitted
    CS->>DB: _validate_parent 再 comment_repo.create flush
    alt is_anonymous 為 false
        UC->>UR: map_public_identity_by_user_ids
    end
    UC->>UC: _to_read 組成 CommentRead
    UC->>DB: session.commit 唯一一次
    UC->>R: publish_event 頻道 note:id:comments 事件 comment_created
    Note over UC,R: 盡力而為 失敗只記 warning
    UC-->>EP: CommentRead
    EP-->>C: ResponseSchema CommentRead
```

- commit 由 `CommentUseCase` 負責（Service 只提供 `create_comment_uncommitted`）；回應在 commit 前組好，避免 commit 後查 identity 失敗導致重送重複留言（程式註解 L-053）；推播在 commit 後才發。
- 回覆規則（`CommentService._validate_parent`）：`parent_comment_id` 為 None 即頂層；父留言不存在拋 `NotFoundError`；父留言不同 `note_id` 拋 `BusinessError`；父留言本身已有 `parent_comment_id` 拋 `BusinessError`（只能回覆頂層，不支援巢狀）。
- 匿名：`is_anonymous=true` 時仍寫入真實 `user_id`，但 `_to_read` 的 `author_uuid` 與 `author_nickname` 皆為 null；列表讀取時匿名留言不查 identity。
- 已軟刪除留言仍留在列表原位，`is_deleted=true`、`content=null`；列表查詢刻意不過濾軟刪除。
- `PATCH .../comments/{comment_id}`：僅留言本人可編輯（作者筆記擁有者或 admin 不可代編）、只能改 `content`；同樣先檢查筆記為 public，commit 後發布 `comment_updated`（`CommentRead`）。
- `DELETE .../comments/{comment_id}`：由 `CommentService.delete_comment` 直接處理，留言本人、筆記作者或 admin 可刪；軟刪除、commit 後發布 `comment_deleted`，內容為 `CommentPatch`（`content=None`、`is_deleted=True`）。此路徑不重新檢查筆記是否 public。
- 寫入類端點的 rate limit 為 `comment_write_times = 10`、`comment_write_seconds = 60`（設定預設值）。
- 讀取：`GET /v1/notes/{note_id}/comments` 免登入（`PublicNoteReadRateLimitDep`），頂層留言分頁、回覆一次批次取回不計分頁；`GET /v1/notes/{note_id}/comments/mine` 需登入，筆記非公開時回空陣列。

### 4b. 訂閱與 WebSocket 推送
`WebSocket /v1/notes/{note_id}/ws`（免登入，只驗證筆記為 public）。

```mermaid
sequenceDiagram
    participant W as WSClient
    participant EP as WsEndpoint
    participant UC as CommentUseCase
    participant CM as ConnectionManager
    participant R as Redis
    participant SUB as RealtimeSubscriber

    W->>EP: WebSocket handshake
    EP->>W: accept
    EP->>R: check_rate_limit bucket note_comments_ws_connect
    EP->>UC: ensure_commentable_note
    Note over EP: 限流失敗 close 1013<br/>非 public close 1008
    EP->>CM: can_connect 檢查 room 與 IP 上限
    EP->>CM: connect room note:id:comments
    Note over EP,CM: 之後只 receive_text 保持連線<br/>斷線時 finally 呼叫 disconnect
    R-->>SUB: pmessage 來自 psubscribe note:*:comments
    SUB->>SUB: _dispatch 解析 envelope
    alt event 為 force disconnect 保留事件
        SUB->>CM: disconnect_room code 1008
        CM-->>W: close 1008
    else 一般留言事件
        SUB->>CM: broadcast_local room 與 raw 訊息
        CM-->>W: send_text event 與 data
    end
```

- 每個 worker 各有一份 `ConnectionManager`（app 級 singleton，經 `ConnectionManagerDep` 注入）與一個 `RealtimeSubscriber`（`start_realtime_subscribers` 依 `NOTE_COMMENTS_CHANNEL_PATTERN = "note:*:comments"` 啟動）；WebSocket 物件只存在接收連線的 process，純記憶體廣播無法跨 process，因此由 Redis Pub/Sub 讓所有 worker 都收到事件，各自推給本機連線。
- 共用傳輸機制放在 `app/core/realtime/`，不綁業務模型，供 Note 與 Chat 共用；避免新增可被其他 Service 注入的 Infrastructure Feature，維持 `file/` 是唯一例外的邊界。
- room key 與 publish 頻道都由 `note_comments_channel(note_id)` 產生，才能對到同一批連線。
- WS 訊息信封為 `{"event": ..., "data": ...}`；事件值來自 `CommentEventType`：`comment_created`、`comment_updated`、`comment_deleted`。
- WS 連線本身不寫入留言；只接收 server 推送。發文者自己的連線也會收到自己的事件。
- 連線上限來自 `settings.REALTIME.max_connections_per_room` 與 `max_connections_per_ip`（預設數值未讀）；WS 連線 rate limit 預設 `note_comments_ws_connect_times = 10`、`note_comments_ws_connect_seconds = 60`，超限或容量滿都以 close code 1013 關閉。
- 筆記離開 public（作者改私人、Admin takedown、作者刪除）時，`NoteService._close_comment_room` 在 commit 後發布 `publish_force_disconnect(code=1008)`；`RealtimeSubscriber._dispatch` 依 `FORCE_DISCONNECT_EVENT` 判斷後呼叫 `disconnect_room`，不轉發給前端。
- `publish_event` 與 `publish_force_disconnect` 都是盡力而為，Redis 失敗只記 warning；資料庫為真相來源。
- `RealtimeSubscriber._listen` 斷線會重連（延遲 3 秒），連續失敗達 3 次才以 `logger.exception` 告警。
- note 的 subscriber 未設定 `recipient_guard`（只有 chat 那份有），且 note 連線登記時未帶 `user_id`。

## 待確認
- `admin_router` 掛載到 API 的完整前綴（例如是否為 `/v1/admin/notes/...`）：只讀了 `admin/__init__.py` 的 `include_router(..., prefix="/notes")` 與 router-level `get_current_superuser`，未追到上層 prefix。
- `settings.REALTIME.max_connections_per_room`、`max_connections_per_ip` 的預設值：未讀 `app/core/config.py` 該段。
- `require_module` 呼叫的 `ModuleAvailabilityService.ensure_available` 實作與 ADR-0010（全域模組開關）細節：只讀了 `permissions.py`，未讀該 service 與 ADR 內文。
- `docs/adr/` 內沒有找到專門談 note 可見性、公開瀏覽或即時推播的 ADR（檔名與 grep 都沒有命中）；可見性規則的依據是 `CONTEXT.md` 與程式碼。
- `NoteVisibility.PROFILE`：程式僅定義列舉與 schema 說明，未讀到任何寫入或轉移它的程式，因此狀態圖沒有畫它。
- 留言 `delete_comment` 未檢查筆記是否仍為 public（與 create／update 不同）；是否為刻意設計未查 `docs/decisions/known-design-decisions.md` 確認。
- `NoteSearchParams.visibility` 使用完整 `NoteVisibility`，可篩到 `profile`，但該值在正常 API 流程中無法寫入；未確認是否有其他管道寫入。
- 前端 `useNoteComments.ts` 的處理不在本專案讀取範圍，僅引用程式註解所述。
