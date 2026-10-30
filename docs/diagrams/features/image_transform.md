# image_transform 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`
- `docs/adr/0008-background-workers-via-redis-streams.md`、`docs/adr/0009-image-transform-styles-in-database.md`
- `docs/planning/image-transform-engine.md`、`docs/operations/image-toon-redis-acl.md`
- `app/api/v1/endpoints/image_transform.py`、`app/api/v1/endpoints/admin/image_transform.py`、`app/api/v1/endpoints/admin/__init__.py`、`app/api/v1/api.py`（僅讀路由掛載與 router-level 依賴）
- `app/features/image_transform/constants.py`、`app/features/image_transform/model_inventory.py`、`app/features/image_transform/result_consumer.py`
- `app/features/image_transform/models/image_transform_job.py`、`app/features/image_transform/models/image_transform_style.py`
- `app/features/image_transform/repositories/image_transform_job_repo.py`、`app/features/image_transform/repositories/image_transform_style_repo.py`
- `app/features/image_transform/services/image_transform_service.py`、`app/features/image_transform/services/image_transform_style_service.py`
- `app/features/image_transform/schemas/image_transform_schema.py`、`app/features/image_transform/schemas/generation_params_schema.py`、`app/features/image_transform/schemas/job_message_schema.py`、`app/features/image_transform/schemas/model_inventory_schema.py`、`app/features/image_transform/schemas/style_admin_schema.py`
- `app/features/file/services/file_service.py`（`commit_or_cleanup`、`_upload_file_uncommitted`、`_store_upload`、`register_generated_image_uncommitted`、`discard_generated_file`、`purge_unregistered_generated_files`、`_generated_file_path`）
- `app/use_cases/file/admin_file_use_case.py`（僅讀 Job 引用檔案的孤兒判斷部分）
- `app/core/setup/lifespan.py`、`app/core/config.py`（`ImageTransformConfig`、`RateLimitConfig`、測試模式覆寫）、`app/core/rate_limit.py`
- `app/api/dependencies/guards/rate_limit.py`、`app/api/dependencies/guards/permissions.py`（`require_module`）、`app/api/dependencies/guards/auth.py`（`get_current_superuser`）、`app/api/dependencies/providers/services.py`
- `app/shared/constants.py`（`ImageTransformStatus`、`ModuleCode.IMAGE_TOON`）
- `workers/image_toon/main.py`、`workers/image_toon/consumer.py`、`workers/image_toon/contract.py`、`workers/image_toon/config.py`、`workers/image_toon/pipeline.py`、`workers/image_toon/renderer.py`、`workers/image_toon/inventory.py`、`workers/image_toon/presets.py`、`workers/image_toon/Dockerfile`
- `workers/image_toon/engine.py`（僅讀前 60 行與函式清單）、`workers/image_toon/tune.py`（僅讀函式清單，未逐行讀）
- `deploy/docker/docker-compose-deploy.yml`（`backend`、`redis`、`image_toon` 服務區段）、`Dockerfile`、`deploy/scripts/entrypoint.sh`（後端以 `--workers 4` 啟動）
- `app/core/factory.py`（以 `settings.API_V1_STR` 掛載 API）

## 概觀
- image_transform 讓具備 `IMAGE_TOON` 模組的使用者上傳圖片，選一個由管理員維護的 Style（資料庫列），交給獨立的 `image_toon` worker 以 CPU 跑 Stable Diffusion 1.5 圖轉圖，結果為 WebP 圖片。
- API 擁有全部持久狀態（`image_transform_jobs`、`image_transform_styles`、`file_resources`）；worker 不連資料庫、不 import `app`，只透過 Redis Stream（`jobs:image_toon`、`jobs:image_toon:results`、`jobs:image_toon:dead`）與共用的 `uploads` 目錄（單一檔名）溝通。
- 建立 Job 時 API 決定完整 Generation Params（含實際 seed）並存成快照 `params`，job 訊息為 v2、結果訊息為 v1（status 含 `started`）。
- API 端由 `ImageTransformResultConsumer`（lifespan 啟停、每個 uvicorn process 一份、共用同一個 consumer group）回寫結果、掃描逾時、清除殘留輸出檔。
- 管理員可維護 Style、查看 worker 回報的 Model Inventory（Redis key `image_toon:models`，帶 TTL）並試轉（Trial Run，`is_trial`）。
- 對外服務：PostgreSQL、Redis；本流程未讀到 Resend、Turnstile、Sentry 被此 feature 使用。

## 1. 使用者建立轉換 Job
`POST /v1/image-transforms`（multipart：`file`、`style_id`、可選 `strength`／`steps`／`guidance_scale`／`seed`）。router 掛 `require_module(ModuleCode.IMAGE_TOON)`，handler 注入 `CurrentUser` 與 `ImageTransformCreateRateLimitDep`。`GET /v1/image-transforms/options`、`GET /v1/image-transforms`、`GET /v1/image-transforms/{job_id}` 為同 router 的讀取端點。

```mermaid
sequenceDiagram
    participant C as Client
    participant G as Guards
    participant EP as Endpoint
    participant S as ImageTransformService
    participant FS as FileService
    participant DB as PostgreSQL
    participant R as Redis

    C->>G: POST image-transforms multipart
    G->>R: require_module 檢查全域停用 (非 admin)
    G->>R: check_rate_limit bucket image_transform_create
    G->>EP: 通過
    EP->>S: create_job user_id file style_id overrides
    S->>DB: style_repo.get_not_deleted active_only
    Note over S: 風格不存在或停用 拋 NotFoundError
    S->>S: _resolve_user_params 風格參數加覆寫並決定 seed
    S->>DB: lock_user_job_creation 取得 per-user 交易鎖
    S->>DB: count_pending_by_user
    Note over S: 大於等於 3 拋 BusinessError
    S->>FS: _upload_file_uncommitted 驗證檔頭並落檔
    FS->>DB: INSERT file_resources flush
    S->>DB: job_repo.create status pending params 快照
    S->>DB: get_job 組 ImageTransformRead
    S->>FS: commit_or_cleanup 唯一一次 commit
    S->>R: XADD jobs:image_toon payload v2 maxlen 10000
    Note over S,R: XADD 失敗只記 log Job 維持 pending
    S-->>EP: ImageTransformRead
    EP-->>C: ResponseSchema ImageTransformRead
```

- commit 由 `ImageTransformService` 透過 `FileService.commit_or_cleanup` 完成，一次同時提交 `file_resources` 與 `image_transform_jobs`；Repository 只 flush；此路徑沒有 Use Case。
- 順序：先 commit，後 XADD（ADR-0008），確保 worker 讀得到 Job 與原圖；commit 前組好回傳內容，組裝失敗走 `cleanup_uncommitted_files` 並重新拋出，避免留下已排入佇列卻回 500 的 Job。
- Redis 用途：限流（sliding window，key 為 `rate_limit:image_transform_create:{ip}`，預設每小時 20 次，Redis 異常時 fail-closed 拋 `RateLimitError`）、模組全域停用檢查、Job Stream。
- 鎖與冪等：建立 Job 先取得 per-user transaction advisory lock，再計 pending 數量與建立，commit／rollback 時釋放。相同請求重送仍會建立新 Job，沒有冪等鍵。
- 錯誤處理：`_enqueue` 只捕捉 `RedisError` 並記錄，Job 之後由第 3 節逾時掃描標記 `failed`；原圖上傳使用 `IMAGE_TRANSFORM_SOURCE_POLICY`，上限 50 MB。
- 權限守衛：`require_module(IMAGE_TOON)`（admin 免檢）、`CurrentUser`、限流。讀取單筆 `get_owned_with_files` 以 `user_id` 限定擁有者，找不到回 `NotFoundError`。
- `GET /options`（`get_options`）：讀 `list_active` 風格與 `_USER_LIMITS`（strength 0.2～0.6、steps 10～30、guidance_scale 3.0～12.0、seed 0～`MAX_SEED`）。`GET /`（`list_jobs`）：`paginate_by_user`，預設 20、最大 100，新到舊。

## 2. Worker 消費 Job
`workers/image_toon/main.py` 啟動後建立 consumer group，`run_consumer` 以 `XREADGROUP`（count 1、`block_ms` 預設 5000）逐筆處理。Redis 連線固定 RESP2。

```mermaid
sequenceDiagram
    participant J as JobStream
    participant W as run_consumer
    participant R as ResultStream
    participant D as DeadStream
    participant P as process_job
    participant U as uploads

    W->>J: XREADGROUP group image_toon_workers id
    J-->>W: entry payload
    alt payload 缺欄位或 JobMessageV2 驗證失敗
        W->>D: XADD 原文 source_entry_id error
        W->>J: XACK
    else 訊息有效
        W->>R: XADD status started (失敗只記 log)
        W->>P: asyncio.to_thread process_job
        P->>U: 驗證檔名 讀原圖 檢查像素上限
        P->>P: renderer.render 載入模型 LoRA 轉換
        P->>U: _atomic_save 暫存檔 rename 為 uuid hex webp
        P-->>W: ResultMessageV1 succeeded 或 failed
        W->>R: XADD 結果 最多 3 次
        W->>J: XACK
    end
```

處理逾時分支：

```mermaid
sequenceDiagram
    participant W as _handle_entry
    participant H as _await_with_heartbeat
    participant R as ResultStream
    participant J as JobStream
    participant OS as Process

    W->>H: 等待 process_job thread
    loop 每 block_ms 且未逾時
        H->>H: _touch_heartbeat
    end
    H-->>W: 超過 job_timeout_seconds 拋 JobTimeoutError
    W->>R: XADD status failed 轉換逾時 Worker 已重啟
    W->>J: XACK
    Note over W,R: 兩步任一 RedisError 只記 log
    W->>OS: os._exit 70 由 compose restart 重啟
```

- worker 不使用資料庫，也沒有 commit；狀態只靠 Stream 與 uploads 檔案。
- Redis 用途：`JOB_STREAM`（`XREADGROUP`／`XACK`，group 預設 `image_toon_workers`，`ensure_consumer_group` 以 `id="0"` 建立，`BUSYGROUP` 視為正常）、`RESULT_STREAM`（`XADD`）、`DEAD_LETTER_STREAM`（`XADD`）、`image_toon:models`（`SET ... EX`、`DEL`，見第 5 節）。遇 `NOGROUP` 會重建 group 後繼續。
- 結果送出：`_publish_result` 最多重送 `_RESULT_PUBLISH_ATTEMPTS = 3` 次（間隔 1 秒 × 第幾次）；第 3 次仍失敗，記錄 warning 並拋出 `RedisError`，**不刪除**已寫出的輸出檔（逾時類錯誤不代表 XADD 未被接受，API 可能已登記該檔；真正未登記的殘留由 API 端 `purge_unregistered_generated_files` 依保留時間清除），此時該筆 job 訊息未 `XACK`，例外往外傳（見 `run_consumer` docstring：會讓容器重啟，且未 ACK 訊息留在 pending list）。
- 死信：只有「無法解析的訊息」進 `jobs:image_toon:dead`（保留原欄位與 `source_entry_id`、`error`）並 `XACK`；本次讀到的程式碼中沒有 API 端讀取死信 Stream 的邏輯。
- `process_job` 的可預期失敗（`JobFailedError`）轉成 `failed` 結果回報：原圖檔名不符 `[0-9a-f]{32}\.(jpg|png|gif|webp)`、原圖不存在、模型檔缺漏（`missing_model_files`）、像素超過 `max_source_pixels`（預設 50,000,000）、原圖無法讀取、模型執行例外（只回報例外類型）、結果圖寫入 `OSError`。
- `ToonRenderer` 同時只保留一個主模型；主模型相同沿用，LoRA／clip_skip／scheduler 組合相同才不重新設定。非 thread-safe，因 worker 一次一筆。
- 逾時：`job_timeout_seconds` 預設 2700 秒（小於 API 端 `PROCESSING_TIMEOUT` 1 小時）。同步推論無法中斷，故靠 `_HUNG_JOB_EXIT_CODE = 70` 結束整個進程；重啟後模型需重新載入。
- 冪等：worker 端沒有去重；未 ACK 的 pending 訊息沒有 `XAUTOCLAIM` 回收（原始碼 TODO）。輸出檔名為新的 `uuid4().hex + .webp`。
- 權限守衛：無 HTTP 介面；輸入檔名與模型檔名皆以 regex 限制為單一檔名（`_SOURCE_FILENAME_PATTERN`、`MODEL_FILENAME_PATTERN`）。

## 3. API 端 ImageTransformResultConsumer
`ImageTransformResultConsumer` 由 `lifespan` 在 `settings.IMAGE_TRANSFORM.result_consumer_enabled` 為真時建立並 `start()`，關閉時 `stop()`。使用專用 Redis 連線（socket timeout 15 秒，大於 `XREADGROUP` 阻塞 5 秒），consumer 名稱為 `{hostname}-{pid}`，group 為 `fatkai_api_image_toon_results`。

```mermaid
sequenceDiagram
    participant L as lifespan
    participant CN as ResultConsumer
    participant R as ResultStream
    participant S as ImageTransformService
    participant DB as PostgreSQL
    participant FS as FileService

    L->>CN: start 建立 asyncio task
    loop _run supervisor
        CN->>R: XGROUP CREATE id 0 mkstream 忽略 BUSYGROUP
        CN->>R: XREADGROUP id 0 先清本 consumer pending
        CN->>R: XREADGROUP count 10 block 5000
        R-->>CN: entries
        CN->>CN: ImageTransformResultMessage 驗證
        CN->>S: apply_result 獨立 AsyncSessionLocal
        S->>DB: 依 status 回寫 見下圖
        CN->>R: XACK 無論成功失敗
        CN->>R: 每 60 秒 XAUTOCLAIM 閒置達 5 分鐘的 pending
        CN->>S: fail_stale_jobs 每 60 秒
        CN->>S: purge_unregistered_outputs 每 3600 秒
        S->>FS: purge_unregistered_generated_files
    end
    L->>CN: stop cancel task
    CN->>R: 檢查本 consumer pending 數量
    opt 沒有 pending
        CN->>R: XGROUP DELCONSUMER
    end
```

`apply_result` 的分支：

```mermaid
sequenceDiagram
    participant S as apply_result
    participant JR as JobRepository
    participant FS as FileService
    participant DB as PostgreSQL
    participant UP as uploads

    alt status 為 started
        S->>JR: mark_started 條件 UPDATE pending 且 started_at 為空
        S->>DB: commit
    else 其他 status
        S->>JR: get_by_id_for_update FOR UPDATE
        alt Job 不存在或非 pending
            S->>DB: rollback
            alt Job 已 succeeded
                Note over S,UP: 略過重送並保留已登記結果檔
            else 其他終態或不存在
                S->>FS: discard_unregistered_generated_file
                FS->>UP: 只刪除符合格式且未登記的輸出檔
            end
        else succeeded 且有 output_filename
            S->>FS: register_generated_image_uncommitted
            FS->>UP: 讀檔頭 stat 大小
            Note over FS: 檔名 副檔名 檔頭型別 大小任一不符 拋 BusinessError
            alt 驗證失敗
                S->>FS: discard_generated_file
                S->>DB: _mark_failed 轉換結果無效 並 commit
            else 驗證通過
                S->>DB: update_instance succeeded result_file_id
                S->>FS: commit_or_cleanup
            end
        else failed 或 succeeded 缺檔名
            S->>DB: _mark_failed 並 commit
        end
    end
```

- commit：`ImageTransformService.apply_result` 自己 commit，每條路徑一次；背景迴圈沒有 FastAPI DI，`_build_service` 依 provider 相同方式手動組裝 service，並以 `AsyncSessionLocal` 開獨立 session。
- Redis 用途：`RESULT_STREAM`（`XREADGROUP`／`XACK`／`XAUTOCLAIM`／consumer group 管理）。啟動時先清本 consumer pending，每 60 秒認領閒置至少 5 分鐘的 pending；停止時有 pending 就保留 consumer 供恢復。`_handle_entry` 對格式錯誤或回寫失敗只記錄後仍 `XACK`，不重試，對應 Job 由逾時掃描標記 `failed`。
- 鎖與冪等：`get_by_id_for_update`（`FOR UPDATE` 加 `populate_existing`）避免同一 Job 重複處理；已成功 Job 的重送保留結果檔，其他終態或不存在的 Job 只清理尚未登記的輸出。`mark_started` 為條件 UPDATE，重複或遲到的 `started` 不覆寫；`fail_stale_jobs` 為批次條件 UPDATE，多個 uvicorn process 各自執行也冪等。
- 逾時掃描 `fail_stale_jobs`：`fail_unstarted_before`（`started_at IS NULL` 且 `created_at` 早於 24 小時，`QUEUE_TIMEOUT`，訊息「等待處理太久，請稍後重新上傳」）與 `fail_started_before`（`started_at` 早於 1 小時，`PROCESSING_TIMEOUT`，訊息「處理逾時，請重新上傳」），同一交易 commit。
- 殘留檔清理：`purge_unregistered_outputs` 呼叫 `FileService.purge_unregistered_generated_files(min_age_seconds=24 小時)`，掃 `UPLOAD_DIR` 中超過保留時間、符合 `[0-9a-f]{32}\.webp` 且 `file_resources` 沒有對應 URL 的檔案，以及 `.{hex}.webp.{hex}.tmp` 暫存檔；失敗只記錄，不中斷結果回寫迴圈。
- 錯誤處理：`_run` supervisor 捕捉 `Exception`（`CancelledError` 除外）記錄後等 5 秒重試；`_complete_succeeded` 在 commit 前任何失敗（含取消）都會 `discard_generated_file`，commit 階段的補償交給 `commit_or_cleanup`（以獨立連線 shielded 重新確認 URL 是否已落地）。
- 權限守衛：無 HTTP 入口；worker 回報的檔名與檔頭一律重新驗證（`_GENERATED_FILENAME_PATTERN`、`sniff_media_mime`、`ALLOWED_IMAGE_TYPES`、副檔名須與型別對應、大小不得超過 `MAX_IMAGE_SIZE`）。
- 測試模式：`Settings` 在測試模式下將 `IMAGE_TRANSFORM` 覆寫為 `result_consumer_enabled=False`（`app/core/config.py`），避免獨立 session commit 繞過整合測試外層交易。

## 4. Job 狀態機
狀態值來自 `ImageTransformStatus`（`pending`、`succeeded`、`failed`）；`started_at` 為欄位而非狀態，Job 排隊與處理中皆維持 `pending`。

```mermaid
stateDiagram-v2
    [*] --> pending : create_job 或 create_trial commit
    pending --> pending : worker 回報 started 寫入 started_at
    pending --> succeeded : 結果訊息 succeeded 且產出檔驗證通過
    pending --> failed : 結果訊息 failed
    pending --> failed : 結果訊息 succeeded 但檔案驗證失敗
    pending --> failed : 未開始且建立超過 24 小時
    pending --> failed : 已開始且超過 1 小時
    succeeded --> [*]
    failed --> [*]
```

- 所有狀態寫入都在 `ImageTransformService`（`apply_result`、`fail_stale_jobs`）與 `ImageTransformJobRepository`（`mark_started`、`_fail_pending`）。終態轉換皆帶 `status == PENDING` 條件（`apply_result` 以鎖定後檢查、批次更新以 WHERE），因此 `succeeded`、`failed` 不會再變動。
- `result_file_id` 只在 `succeeded` 寫入；`error_message` 只在 `failed` 寫入且截斷為 `ERROR_MESSAGE_MAX_LENGTH = 500`；`completed_at` 於兩種終態寫入。
- 已被逾時標記 `failed` 的 Job，若 worker 之後才回報結果，`apply_result` 會略過並僅清理未登記的產出；已由 FileResource 登記的檔案會保留（`docs/planning/image-transform-engine.md` 記載此逾時限制）。
- 程式中沒有 `running` 或 `cancelled` 狀態，也沒有使用者取消 Job 的端點（本次讀到的 endpoint 檔案）。

## 5. 管理員維護 Style、Model Inventory 與試轉
`admin_router` 以 router-level `get_current_superuser` 守衛，掛載在 `/admin`，本 feature 前綴為 `/image-transform`，即完整路徑為 `/v1/admin/image-transform/...`（`app/core/factory.py` 以 `settings.API_V1_STR` 掛載，預設為 `/v1`）。

端點：
- `GET /admin/image-transform/styles`：列出未刪除（含停用）風格。
- `POST /admin/image-transform/styles`：建立風格。
- `PATCH /admin/image-transform/styles/{style_id}`：更新風格。
- `DELETE /admin/image-transform/styles/{style_id}`：軟刪除。
- `GET /admin/image-transform/models`：讀取 Model Inventory。
- `POST /admin/image-transform/trials`（multipart：`file`、`params` JSON 字串）：試轉，另注入 `CurrentSuperUser`。

```mermaid
sequenceDiagram
    participant A as Admin
    participant EP as AdminEndpoint
    participant SS as StyleService
    participant IV as ModelInventoryReader
    participant DB as PostgreSQL
    participant R as Redis

    A->>EP: POST styles 或 PATCH styles id
    EP->>SS: create_style 或 update_style
    alt create
        SS->>DB: code_exists 未刪除者
        Note over SS: 已存在拋 ConflictError
    else update
        SS->>DB: _get_or_404
    end
    SS->>IV: ensure_available params
    IV->>R: GET image_toon:models
    alt key 不存在或格式無法解析
        IV-->>SS: worker_online false
        SS-->>A: ConflictError worker 未上線
    else 有清單
        IV->>IV: 主模型與每個 LoRA 須存在 類型正確 base 為 sd15
        Note over IV: 不符拋 BusinessError 訊息以分號串接
    end
    SS->>DB: style_repo.create 或 update_instance
    SS->>DB: _read 重新讀取 commit 前組回傳
    SS->>DB: commit 唯一一次
    SS-->>EP: ImageTransformStyleAdminRead
    EP-->>A: ResponseSchema
```

Worker 回報清單與 Trial Run：

```mermaid
sequenceDiagram
    participant WK as publish_inventory_forever
    participant R as Redis
    participant A as Admin
    participant S as ImageTransformService
    participant IV as ModelInventoryReader
    participant JS as JobStream

    loop 每 60 秒 直到 stop
        WK->>WK: InventoryScanner.scan 讀 safetensors 檔頭
        WK->>R: SET image_toon:models json EX 180
    end
    A->>S: POST trials file params
    S->>IV: ensure_available params
    IV->>R: GET image_toon:models
    S->>S: _resolve_seed params None
    S->>S: _create_and_enqueue style_id None is_trial true
    S->>JS: XADD job 訊息 v2 (流程同第 1 節)
    WK->>R: 停止時 DEL image_toon:models
```

- commit：`ImageTransformStyleService` 在 create／update／delete 各自 commit 一次；Trial Run 由 `ImageTransformService._create_and_enqueue` 沿用第 1 節的 commit 與 XADD 順序。
- Redis 用途：Model Inventory key `image_toon:models`（worker 以 `SET ... EX 180` 每 60 秒寫入，停機時 `DEL`；API 只讀）。清單缺失即視為 worker 未上線，會阻擋風格寫入與試轉。
- 鎖與冪等：`create_style` 先 `code_exists`，並行競爭時由 partial unique index `uq_image_transform_styles_code_active` 擋下，`DatabaseError` 的 `__cause__` 為 `IntegrityError` 時轉成 `ConflictError`；刪除為軟刪除（`soft_delete`），既有 Job 保留風格關聯與參數快照。
- 分類規則（worker 端 `_classify`）：含 `.lora_down.` 或 `.lora_A.` 的 tensor 為 `lora`；含 `model.diffusion_model.` 的為 `checkpoint`；其餘（例如 VAE）與檔名不合 `MODEL_FILENAME_PATTERN` 者不列入。`base` 依 cross-attention `to_k` 輸入維度判斷（768 為 `sd15`，2048 為 `sdxl`，其餘 `unknown`）。
- 權限守衛：全部 admin 端點由 `admin_router` 的 `get_current_superuser` 守衛（非 admin 拋 `AccessDeniedError`）；`create_trial` 另以 `CurrentSuperUser` 取得 `user_id`，Job 歸屬該管理員，出現在管理員自己的 `GET /v1/image-transforms` 列表。
- 風格 `params` 為 `GenerationParams`（`extra="forbid"`）：`base_model`／LoRA `file` 須符合 `^[A-Za-z0-9_.-]+\.safetensors$`，LoRA 最多 5 個，`size` 為 256～1024 且 8 的倍數，`scheduler` 為 `dpmpp_2m_karras` 或 `euler_a`。`ImageTransformStyleUpdate` 對 `name`、`description`、`is_active`、`sort_order`、`params` 明確傳 `null` 會驗證失敗。

## 6. 部署元件與資料流
依 `deploy/docker/docker-compose-deploy.yml` 的 `redis`、`image_toon` 區段、`workers/image_toon/Dockerfile` 與程式碼常數繪製；`backend` 服務區段未讀。

```mermaid
flowchart LR
    C[Client] -->|POST image-transforms 與讀取| API[API uvicorn processes]
    AD[Admin] -->|admin image-transform| API
    API -->|commit Job 與 FileResource| PG[(PostgreSQL)]
    API -->|XADD job v2| JS[[jobs:image_toon]]
    JS -->|XREADGROUP image_toon_workers| WK[image_toon worker]
    WK -->|XADD started succeeded failed| RS[[jobs:image_toon:results]]
    WK -->|XADD 無法解析的訊息| DS[[jobs:image_toon:dead]]
    RS -->|XREADGROUP fatkai_api_image_toon_results| RC[ResultConsumer in API]
    RC --> API
    WK -->|SET EX 180 DEL| INV[[image_toon:models]]
    INV -->|GET| API
    API -->|寫入原圖| UP[/uploads/]
    UP -->|讀原圖| WK
    WK -->|atomic 寫入結果 webp| UP
    UP -->|讀檔頭 登記 FileResource| RC
    MD[/models/ 唯讀掛載/] -->|載入 safetensors| WK
    HF[(image_toon_hf_cache)] -->|HF_HOME 設定檔快取| WK
    RC -->|每 60 秒逾時掃描 每 3600 秒清殘留檔| PG
```

- Compose：`image_toon` 屬 `profiles: ["workers"]`（伺服器 `.env` 設 `COMPOSE_PROFILES=workers` 才啟動）、`restart: unless-stopped`、`cpus: "2"`、`cpu_shares: 128`、`mem_limit`／`memswap_limit` 為 `9g`。只帶 Redis 連線資訊，正式部署使用專用 `image_toon` 帳號與 `IMAGE_TOON_REDIS_PASSWORD`；掛載 `uploads`（可寫）、`models`（唯讀）、`image_toon_hf_cache`。
- Worker 停機期間，Job 留在 `jobs:image_toon`；超過 24 小時未開始者由 API 標記 `failed`（ADR-0008、第 3 節）。
- Dockerfile：固定 uid／gid 999 以配合 API 的 `appuser` 寫入共用 uploads；healthcheck 檢查 `/tmp/image_toon_heartbeat` 是否在 60 秒內更新。
- 正式部署已採用 `docs/operations/image-toon-redis-acl.md` 的限權 ACL，Worker 僅能操作 Job／Result／Dead Streams 與 Model Inventory，不能修改 API 的驗證與權限 key。
- Worker 寫入 Result 與 Dead Stream 時使用 `STREAM_MAXLEN=10_000` 與近似裁切；`XACK` 仍不刪除 entry，不能因此將 Stream 描述為沒有長度限制。

## 觀察（非圖）
- `app/features/image_transform/services/image_transform_service.py:158` `ImageTransformService` 直接呼叫 `FileService._upload_file_uncommitted`（底線開頭的方法）；AGENTS.md 將 `_..._uncommitted` 描述為 Service 內供 Use Case 組合的私有方法。`FileService` 屬允許被注入的 Infrastructure Feature。
- `app/features/image_transform/services/image_transform_service.py:195-198` `_enqueue` 捕捉 `RedisError` 只記錄不重新拋出（註解說明 Job 與原圖已 commit，由逾時掃描處理）；AGENTS.md 有「never swallow errors」條文。
- `app/features/image_transform/result_consumer.py:169` `_handle_entry` 對回寫失敗以 `except Exception` 記錄後仍在 `_process_entries`（同檔 :131）`XACK`，不重試（docstring 說明由逾時掃描處理）。
- `app/features/image_transform/result_consumer.py:211` `_build_service` 為背景迴圈手動組裝 `ImageTransformService` 與 `FileService`，未經 `app/api/dependencies/providers/`（docstring 說明背景迴圈無 FastAPI DI）。
- `app/features/image_transform/repositories/image_transform_job_repo.py:30-39`、`:60-69`、`:71-81` `get_by_id_for_update`、`mark_started`、`fail_*_before` 以 Job id 或時間條件存取，沒有 `user_id` owner scope；AGENTS.md 規定 User-owned 資源查詢需 owner scope。這幾個方法只被 worker 結果回寫與逾時掃描呼叫（本次讀到的呼叫點）。
- `app/api/v1/endpoints/admin/image_transform.py:112-114` 與 `app/features/image_transform/repositories/image_transform_style_repo.py:207-210` 後台 `GET /styles` 回傳全部未刪除風格，無分頁；AGENTS.md 規定 List API 需分頁，除非為有界靜態集合。
- `app/features/image_transform/repositories/image_transform_style_repo.py:201-205` 使用者端 `list_active` 亦無分頁（供 `GET /options` 使用）。
- `app/api/v1/endpoints/admin/image_transform.py:172-185` `POST /trials` 沒有注入 `ImageTransformCreateRateLimitDep`；同時 pending 上限仍由 `_create_and_enqueue` 檢查。
- `app/features/image_transform/services/image_transform_service.py:111` `apply_result` 忽略 `mark_started` 的回傳值（是否有更新到列）。
- `workers/image_toon/inventory.py:121` worker 使用 `datetime.now(UTC)`；AGENTS.md 禁止在業務程式碼使用，但 worker 明定不 import `app`（ADR-0008），無法使用 `app/utils/date_utils.py`。

## 待確認
- `workers/image_toon/engine.py` 只讀前 60 行與函式清單（`load_pipeline`、`configure_pipeline`、`transform_image`、`_load_lora`、`_apply_clip_skip`、`_fit_size`），LoRA 載入與 clip_skip 細節未繪入圖；`workers/image_toon/tune.py` 為離線調參工具（`make tune-image-toon`），未逐行讀，也未繪入圖。
- `app/api/v1/docs/image_transform_doc.py`、`app/api/v1/docs/admin/image_transform.py` 的錯誤回應清單未讀。
- 各端點實際回傳的 HTTP 狀態碼對應（`BusinessError`、`ConflictError`、`NotFoundError`、`RateLimitError`、`RedisUnavailableError`）需查 `app/core/exceptions/`，本文件未讀。
- worker 未 `XACK` 的 pending 訊息（結果 XADD 連續失敗後例外外拋，或進程被強制終止）在重啟後是否會被重新處理：`run_consumer` 只以 `>` 讀取新訊息，且原始碼註明 `XAUTOCLAIM` 為 TODO；本文件未驗證實際行為。
- API Result consumer 中途取消可能留下未 ACK 訊息；恢復路徑已由 own pending drain／`XAUTOCLAIM` 與保留有 pending 的 consumer 處理，相關真 Redis 驗證見 `tests/integration/test_image_transform_result_consumer_redis_integration.py`，不等於完整程序斷電測試。
- `ImageTransformStatus` 在資料庫層是否有 CHECK 約束、migration 是否 seed `cartoon`／`illustration` 風格（CONTEXT.md 記載由 migration seed），未讀 `deploy/migrations`。
