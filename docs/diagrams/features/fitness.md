# fitness 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`
- `docs/adr/0003-public-food-wiki-edit-no-version-history.md`、`docs/adr/0006-pwa-offline-sync-pilot-body-metric.md`、`docs/adr/0007-pwa-offline-sync-full-module-rollout.md`（僅讀與 fitness 相關段落）
- `docs/decisions/known-design-decisions.md`（§10、§17、§25 圖片替換段、§35 及 fitness 相關列）
- `app/api/v1/endpoints/fitness/__init__.py`、`app/api/v1/endpoints/fitness/exercise.py`、`app/api/v1/endpoints/fitness/workout.py`
- `app/api/v1/endpoints/admin/exercise.py`、`app/api/v1/endpoints/admin/__init__.py`（僅讀路由掛載與 router-level 依賴）
- `app/features/fitness/constants.py`、`app/features/fitness/utils.py`
- `app/features/fitness/models/exercise.py`、`app/features/fitness/models/workout_session.py`、`app/features/fitness/models/workout_set.py`
- `app/features/fitness/repositories/exercise_repo.py`、`app/features/fitness/repositories/workout_session_repo.py`、`app/features/fitness/repositories/workout_set_repo.py`、`app/features/fitness/repositories/_loaders.py`
- `app/features/fitness/services/exercise_service.py`、`app/features/fitness/services/workout_service.py`
- `app/features/fitness/use_cases/get_workout_dashboard.py`、`app/features/fitness/use_cases/get_filter_metadata.py`、`app/features/fitness/use_cases/manage_own_exercise_image.py`、`app/features/fitness/use_cases/manage_public_exercise_image.py`
- `app/features/fitness/schemas/exercise_schema.py`、`app/features/fitness/schemas/workout_schema.py`（僅讀 class 與欄位限制）
- `app/features/file/services/file_service.py`（`upload_file`、`commit_or_cleanup`、`get_file_by_id_for_update`、`cleanup_uncommitted_files`、`_upload_file_uncommitted`、`_replace_file_uncommitted`、`_commit_definitely_missing` 等）
- `app/database/base.py`（`SyncUUIDMixin`）
- `app/api/dependencies/guards/permissions.py`、`app/api/dependencies/guards/rate_limit.py`、`app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`、`app/api/dependencies/providers/repos.py`
- `app/features/*/services/module_availability_service.py` 中的 `ensure_available`（僅讀該方法）
- `app/core/config.py`（僅 grep `workout_write_*`）、`app/shared/constants.py`（`ModuleCode`、`WORKOUT_SETS_MAX_PER_SESSION`）

## 概觀
- fitness feature 分兩個子域：動作庫 Exercise（`/v1/exercises`，需 `EXERCISE_LIB` 模組）與訓練紀錄 WorkoutSession／WorkoutSet（`/v1/workout-logs`，需 `WORKOUT_LOG` 模組）；另有 Admin 動作管理 `/admin/exercises`（僅圖片與列表）。
- Exercise 為 wiki 式共筆目錄：Public 根項目（`parent_id IS NULL`、`is_public=True`）任何有模組者可編輯，使用者實際使用的一律是自己的 Private Fork（`parent_id` 指向根、`is_public=False`）。
- WorkoutSession 連同 WorkoutSet 是單一不可切分的同步單位；離線同步靠 `SyncUUIDMixin.client_uuid`（全表 unique）做冪等建立。
- 動作代表圖片是共享 live asset：Public 根原地替換 `FileResource`，Fork 則改指向自己新上傳的 `FileResource`，檔案落地與 commit 補償由 `FileService` 負責。
- 對外服務：PostgreSQL；Redis 僅用於 `require_module` 的模組全域停用檢查與 `WorkoutWriteRateLimitDep`。本 feature 程式碼未讀到 Resend、Turnstile、Sentry 相關呼叫。

## 1. 動作（Exercise）建立：建立即分支與唯一性
`POST /v1/exercises/`（router 掛 `require_module(ModuleCode.EXERCISE_LIB)`、注入 `CurrentUser`）。手打全新動作一律回傳呼叫者自己的私人 Fork，而不是 Public 根本身；同名同部位已有 Public 根時直接 Fork 該根。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant ES as ExerciseService
    participant ER as ExerciseRepository
    participant FK as fork_exercise
    participant DB as PostgreSQL

    C->>EP: POST exercises
    EP->>ES: create_exercise
    ES->>ER: get_by_user_and_client_uuid
    alt 已存在 含已刪除 tombstone
        ER-->>ES: 既有 Exercise
        ES-->>EP: ExerciseRead 直接回傳
    else 不存在
        ES->>ER: get_public_by_name_and_part
        alt 已有同名同部位 Public 根
            ES->>ES: _fork_public_with_own_details
            ES->>ER: get_by_id_for_update 鎖 Public 根
            ES->>ER: get_by_user_and_client_uuid 再查一次
            ES->>FK: fork_exercise 帶 client_uuid
            ES->>ER: update_instance 覆寫 exercise_type 與 description
        else 無 Public 根
            ES->>ER: create 公開根 client_uuid 為新 uuid4
            Note over ES,DB: begin_nested SAVEPOINT 包住
            ER->>DB: INSERT 並 flush
            ES->>FK: fork_exercise 帶使用者 client_uuid
        end
        ES->>ER: get_read_by_id_fresh 重新載入含 image_file
        ES->>DB: session.commit 唯一一次
        ES-->>EP: ExerciseRead 私人 Fork
    end
    EP-->>C: ResponseSchema ExerciseRead
```

- commit 由 `ExerciseService` 負責（`create_exercise` 與 `_fork_public_with_own_details` 各自在 Fork 完成後 commit 一次）；Repository 只 flush；此路徑沒有 Use Case。
- 冪等：`get_by_user_and_client_uuid` 以 `creator_id + client_uuid` 查詢且刻意包含已刪除列（回傳 tombstone，見 known-design §17）。公開根本身用 `uuid4()` 當 `client_uuid`，把使用者送出的 `client_uuid` 留給 Fork，離線重送才會命中 Fork。
- 鎖：`_fork_public_with_own_details` 先鎖 Public 根再以 `client_uuid` 重查，避免並行同 key 重送以本次 payload 覆寫既有 Fork（程式註解標示 L-042）。
- 唯一性（DB 後盾，known-design §10）：`uq_exercise_public_root_active` 為 `(lower(name), lower(COALESCE(part,'')))` 於 `parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL`；`uq_exercise_fork_active` 為 `(creator_id, parent_id)` 於 `parent_id IS NOT NULL AND deleted_at IS NULL`。索引不含 `exercise_type`。
- 併發衝突：建立根時 `DatabaseError` 且 `__cause__` 為 `IntegrityError` 會依序重查 `client_uuid`、Public 根；都沒有才拋 `ConflictError`（`_DUPLICATE_EXERCISE_MESSAGE`）。非 IntegrityError 原樣 `raise`。
- Fork 撞名分支只覆寫 `exercise_type`、`description`（`_apply_own_details` 排除 `name`、`part`、`client_uuid`）。
- `_serialize_forked` 在 commit 前以 `get_read_by_id_fresh`（joinedload `image_file`）重查，避免 `lazy="raise"` 造成序列化失敗。
- 權限守衛：`require_module(EXERCISE_LIB)`（admin 免檢；一般使用者驗 JWT `active_modules`，再查 Redis 停用集合，Redis 失敗 fail-closed 503）。此 POST 未見 rate limit 依賴。

## 2. 動作 Fork 內部流程（`fork_exercise`）
`app/features/fitness/utils.py` 的共用函式，由 `ExerciseService`（建立即分支）與 `WorkoutService`（引用動作記錄組數）呼叫；只 flush 不 commit。

```mermaid
flowchart TD
    A[fork_exercise 傳入 exercise_id 與 user_id] --> B[get_by_id_for_update 鎖原始動作]
    B -->|找不到| E1[NotFoundError]
    B --> C{原始動作是 Private 且 creator 是自己}
    C -->|是| R1[直接回傳原動作]
    C -->|否| D{原始動作是 Private 且 creator 不是自己}
    D -->|是| E2[AccessDeniedError]
    D -->|否| F[get_forked_item_for_update 找自己既有 active Fork]
    F -->|有| R2[回傳既有 Fork]
    F -->|無| G[_clone_exercise_fields 複製欄位]
    G --> H[begin_nested SAVEPOINT 內 create]
    H -->|成功| R3[回傳新 Fork]
    H -->|DatabaseError 且 cause 為 IntegrityError| I[get_forked_item_for_update 重查]
    I -->|有| R2
    I -->|無| E3[原樣 raise]
```

- `_clone_exercise_fields` 排除 `id`、`creator_id`、`last_editor_id`、`parent_id`、`is_public`、時間戳、`deleted_at`、`client_uuid`；其餘含 `image_file_id` 一併複製（Fork 共用同一個 `FileResource`，符合 known-design §35）。
- Fork 的 `client_uuid` 取呼叫端指定值，否則 `uuid4()`。
- 鎖順序：先鎖原始動作再鎖 Fork，與刪除共用排序以避免 FK 競態（程式註解）。
- 原始動作若不是 Public 根而是他人 Fork，其 `is_public=False` 且 creator 不同，會落入 `AccessDeniedError` 分支。

## 3. 動作更新與刪除
`PATCH /v1/exercises/{exercise_id}`、`DELETE /v1/exercises/{exercise_id}`（同為 `require_module(EXERCISE_LIB)`、注入 `CurrentUser`）。PATCH 對 Public 根是 Wiki 編輯，不產生 Fork（ADR-0003）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant ES as ExerciseService
    participant ER as ExerciseRepository
    participant DB as PostgreSQL

    C->>EP: PATCH exercises id
    EP->>ES: update_exercise
    ES->>ER: get_read_by_id_for_update FOR UPDATE of exercises
    alt 不存在
        ES-->>EP: NotFoundError
    else Private 且 creator 不是自己
        ES-->>EP: AccessDeniedError
    end
    ES->>ES: 比對 exclude_unset 欄位與現值 得 actual_updates
    alt 無實際變更
        ES-->>EP: ExerciseRead 不 commit
    else 有變更
        opt 改 name 或 part 且為 Public
            ES->>ER: is_exercise_exists 排除自己
            ER-->>ES: 已存在則 ConflictError
        end
        ES->>ER: update 並寫 last_editor_id
        ER->>DB: UPDATE 並 flush
        ES->>ER: get_read_by_id_fresh
        ES->>DB: session.commit
        ES-->>EP: ExerciseRead
    end

    C->>EP: DELETE exercises id
    EP->>ES: delete_exercise
    ES->>ER: get_by_id_for_update
    Note over ES: creator 不是自己時<br/>僅 Public 根且呼叫者為 admin 才放行
    ES->>ER: has_dependencies WorkoutSet 或 Fork 引用
    alt 有依賴
        ES->>ES: soft_delete 並明確設 updated_at 為 now_utc
    else 無依賴
        ES->>ER: delete 實體刪除
        opt DatabaseError 且 cause 為 IntegrityError
            ES->>DB: session.rollback
            ES->>ER: soft_delete 改軟刪除
        end
    end
    ES->>DB: session.commit
    ES-->>EP: True
```

- commit 由 `ExerciseService` 負責；此路徑沒有 Use Case。
- 讀取權限：`GET /v1/exercises/{exercise_id}` 走 `_get_authorized_exercise`，Private 只有 creator 可讀，Admin 也不例外；Public 任何有模組者可讀。
- PATCH 只鎖 exercises 本身（`with_for_update(of=self.model)`），避免與並行 hard DELETE 競態。`ExerciseUpdate` 的 `name` 允許省略但不可為 null（`reject_required_field_nulls`）。
- 唯一性預檢只在 `exercise.is_public` 時執行；DB 層 `IntegrityError` 一律轉 `ConflictError`。
- 刪除權限：creator，或「Public 根 且 `current_user.is_admin`」。已有 WorkoutSet 或 Fork 引用時軟刪除，並明確更新 `updated_at` 讓 PWA `since` 游標不漏掉刪除；否則實體刪除。
- 錯誤處理：找不到 `NotFoundError`、無權 `AccessDeniedError`、重名 `ConflictError`；非 IntegrityError 的 `DatabaseError` 原樣上拋。

## 4. 動作搜尋與離線增量同步
`GET /v1/exercises/`（搜尋，scope 為 `all`／`mine`／`smart`）與 `GET /v1/exercises/sync`（PWA 本地鏡像 pull）。

```mermaid
flowchart TD
    A[GET exercises] --> B[ExerciseService.search_exercises]
    B --> C{scope}
    C -->|ALL| D[所有 Public 加自己的 Private]
    C -->|MINE| E[自己的 Private 加自己建立且尚未被自己 Fork 的 Public]
    C -->|SMART| F[自己的 Private 加尚未被自己 Fork 的 Public]
    D --> G[keyword ilike 名稱 部位 類型]
    E --> G
    F --> G
    G --> H[排序 自己建立者優先 再依 sort_by 與 updated_at 與 id]
    H --> I[_paginate 預設 20 最大 100]
    J[GET exercises sync] --> K[ExerciseService.sync_exercises]
    K --> L[list_changed_since Public 或 creator 為自己 含已刪除]
    L --> M[ExerciseSyncRead 含 deleted_at]
```

- 純讀取路徑，不 commit，不使用 Redis（除 `require_module` 檢查）。
- Scope 條件在 `ExerciseRepository._filter_*_scope`；`_get_forked_parent_ids` 只計 active Fork。
- Sync 游標參數 `since`、`after_id`、`page`、`per_page`（最大 200），由 `validate_sync_cursor` 驗證；查詢委派 `BaseRepository._list_changed_since`（ADR-0007，本次未讀 `_list_changed_since` 本體）。
- Admin 列表 `GET /admin/exercises/` 走 `search_exercises_for_admin`，可依 `is_public`、`creator_id`、keyword 篩選，router-level `get_current_superuser`。

## 5. 訓練紀錄（WorkoutSession／WorkoutSet）建立
`POST /v1/workout-logs/`（router 掛 `require_module(ModuleCode.WORKOUT_LOG)`；注入 `CurrentUser` 與 `WorkoutWriteRateLimitDep`）。Session 與底下 sets 一次原子寫入，引用的動作自動 Fork 成使用者的 Private 動作。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant WS as WorkoutService
    participant SR as WorkoutSessionRepo
    participant FK as fork_exercise
    participant TR as WorkoutSetRepo
    participant DB as PostgreSQL

    C->>EP: POST workout-logs
    Note over EP: rate limit bucket workout_write
    EP->>WS: create_session
    WS->>SR: get_by_user_and_client_uuid
    alt 已存在 含已刪除
        WS->>SR: get_session_with_details include_deleted
        WS-->>EP: WorkoutSessionRead 不重跑 sets
    else 不存在
        WS->>SR: create Session
        Note over WS,DB: begin_nested SAVEPOINT 包住
        opt IntegrityError
            WS->>SR: 重查 client_uuid
            Note over WS: 查無代表 uuid 屬於他人<br/>拋 ConflictError
        end
        loop 每組 set 依序 1 起算 set_order
            WS->>FK: fork_exercise 該 set 的 exercise_id
            WS->>WS: _normalize_set_data weight 2 位 rpe 1 位
            WS->>TR: create WorkoutSet 指向 Fork
        end
        WS->>SR: get_session_with_details
        WS->>DB: session.commit 唯一一次
        WS-->>EP: WorkoutSessionRead
    end
    EP-->>C: ResponseSchema WorkoutSessionRead
```

- commit 由 `WorkoutService` 負責（`create_session` 尾端一次）；Repository 只 flush；此路徑沒有 Use Case，Service 注入 `ExerciseRepository` 與共用函式 `fork_exercise`，未注入其他 Service。
- 冪等：Session 與 sets 視為單一同步單位，`client_uuid` 冪等只作用在 Session 層（`get_by_user_and_client_uuid`，含已刪除列回傳 tombstone）；逐筆 set 的 `client_uuid` 欄位雖在 `WorkoutSetCreate` 與 model 上，建立流程並未用它查詢（`WorkoutService.create_session` 中 set_data 直接寫入）。
- `client_uuid` 全表唯一：同 owner 查無但 INSERT 撞 unique 時拋 `ConflictError`（`用戶端識別碼衝突`），而非 500。
- 輸入限制：`sets` 最多 `WORKOUT_SETS_MAX_PER_SESSION = 100`；`reps > 0`；`end_time` 不可早於 `start_time`（schema `validate_time_range`）；note 最多 1000 字。
- rate limit：`workout_write` bucket，設定預設 30 次／60 秒（`app/core/config.py:121-122`），僅 `POST` 與 `PATCH` 套用；限流實作 `check_rate_limit` 本次未讀。
- 每個 set 的 `fork_exercise` 會逐筆鎖列並可能查詢，這是有 100 組上限的既定設計（known-design 對應條目）。
- 權限：只需 `WORKOUT_LOG`；引用他人 Private 動作時 `fork_exercise` 拋 `AccessDeniedError`；引用不存在動作拋 `NotFoundError`。

## 6. 訓練紀錄更新、刪除、讀取與同步
`PATCH /v1/workout-logs/{session_id}`、`DELETE /v1/workout-logs/{session_id}`、`GET /v1/workout-logs/{session_id}`、`GET /v1/workout-logs/`、`GET /v1/workout-logs/sync`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant WS as WorkoutService
    participant SR as WorkoutSessionRepo
    participant TR as WorkoutSetRepo
    participant FK as fork_exercise
    participant DB as PostgreSQL

    C->>EP: PATCH workout-logs id
    Note over EP: rate limit bucket workout_write
    EP->>WS: update_session
    WS->>SR: get_session_with_details_for_update owner 限定 FOR UPDATE
    WS->>WS: _validate_time_range 合併新舊時間
    alt 有 session 純量欄位
        WS->>SR: update_instance
    else 只改 sets
        WS->>SR: update_instance updated_at 為 now_utc
    end
    opt 請求帶 sets
        loop 每組 set
            WS->>FK: fork_exercise
        end
        WS->>TR: delete_by_session_id 實體刪除舊 sets
        loop 每組 set
            WS->>TR: create 重新編 set_order
        end
    end
    WS->>SR: get_session_with_details
    WS->>DB: session.commit
    WS-->>EP: WorkoutSessionRead

    C->>EP: DELETE workout-logs id
    EP->>WS: delete_session
    WS->>SR: get_session_with_details owner 限定
    WS->>SR: soft_delete
    WS->>TR: soft_delete_by_session_id 留 tombstone
    WS->>DB: session.commit
    WS-->>EP: True
```

- commit 由 `WorkoutService` 負責（各寫入方法尾端一次）；Repository 只 flush。
- 所有查詢以 `user_id` 限定 owner（`WorkoutSession.user_id == user_id`），他人的紀錄視為不存在，回 `NotFoundError`。
- PATCH 帶 `sets` 是「整包覆蓋」：先為每組 set 做 `fork_exercise`（都只 flush），再實體刪除舊 sets 並重建；`sets` 未提供則不動組數。只改 sets 時也明確更新 Session `updated_at`，避免 PWA 游標漏掉。
- DELETE 軟刪除 Session 並將底下 sets 設 `deleted_at`（tombstone），供 pull 同步得知；不同於 PATCH 覆蓋時的實體刪除。
- 讀取：`GET /{session_id}` 用 `get_session_with_details`（排除已刪除）；`GET /` 用 `search_user_sessions`，依 `start_time` 台北曆日過濾（`timestamptz_to_tpe_calendar_date`）並以 title／note `ilike` 搜尋，分頁。
- 同步：`GET /sync` 呼叫 `list_changed_since`，回傳 `WorkoutSessionSyncRead`（含已刪除、含當下 sets），不對 WorkoutSet 逐筆同步。
- Session 讀取使用 `_session_detail_opts`：`noload(user)`、`selectinload(sets)` 加 `joinedload(exercise)` 再載入代表圖片。

## 7. 動作代表圖片：一般使用者（`ManageOwnExerciseImageUseCase`）
`PATCH /v1/exercises/{exercise_id}/image`（router 掛 `EXERCISE_LIB`，此路由另掛 `dependencies=[require_module(ModuleCode.FILES)]`，注入 `CurrentUser`、`FileUploadInput`）。依目標是 Public 根或自己的 Fork 分成兩條分支。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as ManageOwnUC
    participant ER as ExerciseRepository
    participant FS as FileService
    participant DB as PostgreSQL
    participant FSY as Disk

    C->>EP: PATCH exercises id image
    EP->>UC: patch_image
    UC->>ER: get_by_id_for_update 鎖 Exercise
    alt 不存在
        UC-->>EP: NotFoundError
    else parent_id 為 None 是 Public 根
        UC->>UC: _validate_public_root 需 is_public 且非 Fork
        alt image_file_id 為空
            UC->>FS: _upload_file_uncommitted
            FS->>FSY: 寫入新檔
            UC->>ER: update_instance 設 image_file_id
        else 已有圖片
            UC->>FS: get_file_by_id_for_update 鎖 FileResource
            UC->>FS: _replace_file_uncommitted 保留 ID 換 url
            FS->>FSY: 寫入新檔
        end
        UC->>ER: assign_image_to_empty_forks 同交易補空 Fork
        UC->>FS: commit_or_cleanup
        FS->>DB: session.commit
        opt 原本有舊圖
            UC->>FS: delete_from_disk 舊 url
        end
    else 是 Fork
        UC->>UC: creator_id 必須等於 user_id 否則 AccessDeniedError
        UC->>FS: _upload_file_uncommitted 全新 FileResource
        UC->>ER: update_instance 改指向新檔
        UC->>FS: commit_or_cleanup
        FS->>DB: session.commit
    end
    UC-->>EP: FileUploadResponse
    EP-->>C: ResponseSchema FileUploadResponse
```

- commit 由 Use Case 經 `FileService.commit_or_cleanup` 觸發（內部即 `session.commit()`）；Use Case 本身不直接呼叫 `commit()`；Repository 只 flush。這是「單一交易、一次 commit」。
- 鎖順序：先鎖 Exercise（Public 根），再鎖 `FileResource`（known-design §25：root-to-file），序列化初次 attach 與後續實體替換。
- 補償：`assign_image_to_empty_forks` 失敗時 `except BaseException` 呼叫 `cleanup_uncommitted_files([file_record.url])` 後重拋；`_attach_new_image_uncommitted` 內 `update_instance` 失敗同樣清理新檔；commit 失敗或被取消由 `commit_or_cleanup` 用獨立連線確認 row 的 url 是否為 `expected_url`，確定不符才刪檔，確認查詢失敗則保留檔案。
- 舊檔刪除在 commit 之後（`delete_from_disk`），失敗屬 best-effort，不使已 commit 的替換變 500（known-design §25 描述）。
- Public 根分支：任何有 `EXERCISE_LIB` 與 `FILES` 的使用者皆可（wiki 式，不限 creator）；`assign_image_to_empty_forks` 只補 `image_file_id IS NULL` 的直接 Fork，不覆寫已有圖片者。
- Fork 分支：僅 `creator_id == user_id`，Admin 也不例外；舊的共享 `FileResource` 不刪除（可能仍被根或其他 Fork 引用）。
- 上傳驗證（MIME、大小、`FileStorageError`）在 `FileService._store_upload`，本流程僅使用 `_IMAGE_ONLY_POLICY`；細節未逐行追蹤。

## 8. 動作代表圖片：Admin 與同步空 Fork（`ManagePublicExerciseImageUseCase`）
`PATCH /admin/exercises/{exercise_id}/image` 與 `POST /admin/exercises/{exercise_id}/image/sync-forks`（`admin_router` 以 `get_current_superuser` 做 router-level 守衛；`admin` 前綴依 `admin_router` 掛載推得）。

```mermaid
sequenceDiagram
    participant C as Admin
    participant EP as AdminEndpoint
    participant UC as ManagePublicUC
    participant ER as ExerciseRepository
    participant FS as FileService
    participant DB as PostgreSQL

    C->>EP: PATCH admin exercises id image
    EP->>UC: patch_image
    UC->>ER: get_by_id_for_update
    UC->>UC: _validate_public_root
    alt image_file_id 為空
        UC->>FS: _upload_file_uncommitted
        UC->>ER: update_instance 設 image_file_id
        UC->>FS: commit_or_cleanup
    else 已有圖片
        UC->>FS: get_file_by_id_for_update
        UC->>FS: _replace_file_uncommitted
        UC->>FS: commit_or_cleanup
        UC->>FS: delete_from_disk 舊 url
    end
    UC-->>EP: FileUploadResponse

    C->>EP: POST admin exercises id image sync-forks
    EP->>UC: sync_empty_forks
    UC->>ER: get_by_id 並驗證 Public 根
    Note over UC: 無圖片則 BusinessError
    UC->>ER: assign_image_to_empty_forks
    UC->>DB: session.commit
    UC-->>EP: ExerciseImageSyncResult updated_count
```

- `patch_image`：與一般使用者的 Public 根分支相同的替換邏輯，但**不**自動補空 Fork（docstring：不重新指派既有 Fork 的 `image_file_id`）；補 Fork 需另呼叫 `sync-forks`。
- `sync_empty_forks`：commit 由 Use Case 直接 `self.session.commit()`；`_get_public_root` 使用無鎖 `get_by_id`。
- 錯誤：`NotFoundError`（找不到動作）、`BusinessError`（非 Public 根、或根尚未設定代表圖片）。
- `ManageOwnExerciseImageUseCase` 繼承本類別，重用 `_attach_new_image_uncommitted`、`_replace_image_uncommitted`、`_validate_public_root`。

## 9. 訓練 Dashboard 與篩選中繼資料
`GET /v1/workout-logs/filters/metadata`（query：`start_date`、`end_date`）與 `POST /v1/workout-logs/dashboard`（body：`WorkoutAggregationParams`）。皆為 read Use Case，只注入 `WorkoutSessionRepository`，不 commit。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant MU as FilterMetadataUC
    participant DU as DashboardUC
    participant SR as WorkoutSessionRepo
    participant DB as PostgreSQL

    C->>EP: GET workout-logs filters metadata
    EP->>MU: execute user_id start_date end_date
    MU->>SR: get_filter_metadata
    SR->>DB: Session JOIN WorkoutSet JOIN Exercise DISTINCT
    SR-->>MU: WorkoutFilterMetadataRow 清單
    MU->>MU: 去重 titles parts 依 exercise_id 建 ExerciseOption
    MU-->>EP: WorkoutFilterMetadataResponse 排序後

    C->>EP: POST workout-logs dashboard
    EP->>DU: execute user_id params
    DU->>SR: get_dashboard_flat_data 含篩選與閾值
    SR->>DB: 扁平 rows 依部位 動作 日期 組序排序
    SR-->>DU: WorkoutDashboardRow 清單
    DU->>DU: _group_rows 部位 到 動作 到 日期
    DU->>DU: _build_parts_progress 算 max avg volume total_sets
    DU-->>EP: WorkoutDashboardResponse
```

- 兩者皆 owner 限定（`WorkoutSession.user_id == user_id`）並以 `_filter_not_deleted` 排除已刪除 Session；日期以 `timestamptz_to_tpe_calendar_date(start_time)` 的台北曆日與 `start_date`、`end_date` 比較。
- 篩選（`_dashboard_filter_conditions`）：`session_titles`、`exercise_parts`、`exercise_ids` 各為 `IN`；`min_weight_thresholds` 只對有設定門檻的動作保留 `weight >= 門檻` 的組，未設定的動作全保留。各清單最多 `WORKOUT_DASHBOARD_FILTER_MAX_ITEMS = 100` 項，schema 先去重。
- 聚合：無部位的動作歸入「其他」；每日 `max_weight`、`avg_weight`、`total_volume`（`weight * reps` 加總，Decimal 起始值 `Decimal("0")`）經 `decimal_round(..., _DASHBOARD_DECIMAL_PLACES = 2)`；sets 依 `(session_start_time, session_id, set_order, set_id)` 排序、日期依 `record_date` 排序。
- 中繼資料回傳 `session_titles`、`exercise_parts` 排序後清單與依 `id` 排序的 `ExerciseOption`。
- known-design 記載 Diet／Workout Dashboard 保留無界個人歷史讀取（該表列出的取捨）。
- 權限：`WORKOUT_LOG` 模組；`POST /dashboard` 與 `GET /filters/metadata` 未見 rate limit 依賴。

## 10. 依賴注入與守衛總覽
```mermaid
flowchart LR
    R1[fitness_router exercises] -->|router 依賴| G1[require_module EXERCISE_LIB]
    R1 -->|PATCH image 額外| G2[require_module FILES]
    R2[fitness_router workout-logs] -->|router 依賴| G3[require_module WORKOUT_LOG]
    R2 -->|POST 與 PATCH| G4[WorkoutWriteRateLimitDep]
    R3[admin_router exercises] -->|router 依賴| G5[get_current_superuser]
    G1 --> M[ModuleAvailabilityService.ensure_available Redis 停用集合]
    G2 --> M
    G3 --> M
    R1 --> S1[ExerciseServiceDep]
    R1 --> U1[ManageOwnExerciseImageUseCaseDep]
    R2 --> S2[WorkoutServiceDep]
    R2 --> U2[GetWorkoutDashboardUseCaseDep]
    R2 --> U3[GetWorkoutFilterMetadataUseCaseDep]
    R3 --> S1
    R3 --> U4[ManagePublicExerciseImageUseCaseDep]
    U1 --> F[FileServiceDep]
    U4 --> F
```

- 建構：`ExerciseService(session, exercise_repo)`；`WorkoutService(session, workout_session_repo, workout_set_repo, exercise_repo)`；兩個圖片 Use Case 皆為 `(session, exercise_repo, file_service)`；Dashboard／中繼資料 Use Case 只有 `workout_session_repo`。
- `require_module`：admin 免檢；否則逐一比對 `current_user.active_modules`，缺者拋 `AccessDeniedError`，再呼叫 `ensure_available`（Redis `smembers` 停用集合，Redis 失敗轉 503）。授權檢查在前，未授權者一律 403。
- 路由掛載：`fitness_router` 以 `/exercises`、`/workout-logs` 掛在 `api_router`；`/admin/exercises` 由 `admin_router` 掛載。

## 觀察（非圖）
- `app/features/fitness/services/workout_service.py:36-86` 的 `create_session` 從 `def` 到 `return` 共 51 行，AGENTS.md 規定函式最多 50 行（行數以 def 到 return 計；請以專案 lint 為準）。
- `app/features/fitness/use_cases/manage_public_exercise_image.py:53`、`:64` 由 Use Case 直接呼叫 `FileService` 的底線開頭方法 `_upload_file_uncommitted`、`_replace_file_uncommitted`（`ManageOwnExerciseImageUseCase` 經繼承同樣使用）；AGENTS.md 將 `_..._uncommitted` 定位為供 Use Case 組合的路徑，但這些方法定義在 `FileService`（`file_service.py:164`、`:187`）。
- `app/features/fitness/repositories/workout_session_repo.py:109-143`、`:170-223` 的 `get_filter_metadata` 與 `get_dashboard_flat_data` 只以 `_filter_not_deleted` 過濾 `WorkoutSession`，JOIN `WorkoutSet` 時未加 `WorkoutSet.deleted_at IS NULL`（`WorkoutService.delete_session` 會同時軟刪除 sets，`update_session` 覆蓋路徑則實體刪除舊 sets；查詢本身未過濾 set 的 `deleted_at`）。
- `app/features/fitness/services/workout_service.py:24` 的 `__init__` 帶 `# noqa: PLR0913`（參數超過 lint 預設數量），為刻意抑制。
- `app/features/fitness/models/exercise.py:59-67`、`workout_set.py:47-50` 的 model property（`image_url`、`exercise_name`）依賴已載入的 relationship，`lazy="raise"` 下呼叫端需先由 Repository 載入（程式註解與 `_loaders.py` 已說明）。

## 待確認
- `app/core/rate_limit.py` 的 `check_rate_limit` 未讀；`workout_write` bucket 的 Redis key 形式與滑動窗細節僅能引用 `note.md` 的描述，本文件未自行驗證。
- `BaseRepository._list_changed_since`、`_latest_changed_at`、`_paginate`、`_filter_not_deleted`、`update`、`update_instance`、`create`、`delete`、`soft_delete` 的實作本次未讀；圖中僅依方法名稱與呼叫端註解描述。
- `WorkoutSessionRead` 的 `total_volume`、`duration_minutes` computed field 與 `WorkoutSessionUpdate.reject_required_field_nulls` 的細節未逐行讀（schema 僅讀 class 清單與欄位限制）。
- `/admin` 完整路徑前綴（`/v1/admin/exercises`）依 `admin_router` 掛載推得，未逐層確認上層 `api_router` 的前綴。
- `docs/decisions/known-design-decisions.md` 中對 Workout 高成本寫入（每組 Fork 查詢）的取捨僅讀 §（447-454）摘要，未確認 `create_session` 每組逐筆 Fork 是否即該條目所指設計。
- `FileService._store_upload`（MIME／大小驗證、`FileStorageError`）與 `delete_from_disk` 的實作細節未逐行追蹤，圖 7、8 只呈現其呼叫順序。
- `GET /v1/exercises/{exercise_id}` 對已軟刪除但仍被 WorkoutSet 引用的動作回 404（`get_read_by_id` 過濾 `deleted_at`）是依程式推得，WorkoutSession 讀取時 `joinedload(exercise)` 是否會帶出已軟刪除動作未確認。
