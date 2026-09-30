# file 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`
- `deploy/nginx/nginx.conf`、`deploy/docker/docker-compose-deploy.yml`（僅 uploads 掛載）、`docs/operations/backup-and-restore.md`（僅 uploads 相關段落）
- `app/api/v1/endpoints/file.py`、`app/api/v1/endpoints/admin/file.py`、`app/api/v1/endpoints/admin/__init__.py`、`app/api/v1/api.py`（僅 `file.router` 掛載行）
- `app/api/v1/docs/file_doc.py`、`app/api/v1/docs/admin/file.py`
- `app/features/file/constants.py`、`app/features/file/models/file_resource.py`
- `app/features/file/repositories/file_resource_repo.py`
- `app/features/file/services/file_service.py`
- `app/features/file/schemas/file_schema.py`
- `app/features/file/utils/image_sniff.py`、`app/features/file/utils/media_sniff.py`
- `app/use_cases/file/admin_file_use_case.py`、`app/use_cases/file/schemas.py`、`app/use_cases/file/constants.py`
- `app/shared/constants.py`（`ALLOWED_IMAGE_TYPES`、`ALLOWED_VIDEO_TYPES`、`ALLOWED_MEDIA_TYPES`、`FilePurpose`）
- `app/api/dependencies/guards/permissions.py`（`require_module`）、`app/api/dependencies/providers/services.py`（`get_file_service`）
- 使用方：`app/features/nutrition/use_cases/manage_own_food_item_image.py`、`app/features/nutrition/use_cases/manage_public_food_item_image.py`、`app/features/fitness/use_cases/manage_own_exercise_image.py`、`app/features/fitness/use_cases/manage_public_exercise_image.py`（僅讀 grep 命中的呼叫行與 nutrition 版全文）、`app/features/note/services/note_service.py`（僅 `get_owned_files_by_urls_for_update` 呼叫處）、`app/features/note/utils/file_urls.py`（僅 URL pattern）、`app/features/date_invite/services/date_location_service.py`、`app/features/image_transform/services/image_transform_service.py`、`app/features/image_transform/result_consumer.py`、`app/api/v1/endpoints/image_transform.py`

## 概觀
- file 是唯一的 Infrastructure Feature：`FileService` 負責實體檔案（`settings.UPLOAD_DIR`，預設 `uploads`）的驗證、落檔、補償清理與 `FileResource` 記錄，任何 Service 或 Use Case 皆可注入。
- `FileResource` 一列代表一個實體檔案（欄位：`user_id`、`url`、`filename`、`file_type`、`purpose`）；「被誰引用」不記在此表，由各 owning feature 自行維護，`AdminFileUseCase` 跨 feature 聚合。
- 檔案 URL 形如 `{API_V1_STR}/files/public/{uuid4hex}{ext}`，實體檔案平放在 uploads 根目錄，只接受單一檔名。
- 型別判定一律依檔頭 magic bytes（`sniff_media_mime`），不信任 client 的 Content-Type 與檔名副檔名；圖片上限 10 MB、影片上限 200 MB，只有 Admin 素材庫接受影片。
- 外部資源：本機磁碟（uploads）、PostgreSQL；file feature 本身不使用 Redis（圖片轉換 worker 使用 Redis Stream，見第 7 節）。

## 1. 一般檔案上傳
`POST /v1/files/upload`（multipart，欄位 `file`；router 掛 `require_module(ModuleCode.FILES)`，注入 `CurrentUser`）。nginx 對此路徑 `client_max_body_size 50M`，應用層再依實際型別判定大小上限。

```mermaid
sequenceDiagram
    participant C as Client
    participant NG as nginx
    participant EP as Endpoint
    participant FS as FileService
    participant FR as FileResourceRepo
    participant DK as Disk
    participant DB as PostgreSQL

    C->>NG: POST /v1/files/upload
    Note over NG: client_max_body_size 50M<br/>超過即由 nginx 截斷
    NG->>EP: proxy_pass backend
    EP->>EP: require_module FILES 與 CurrentUser
    EP->>FS: upload_file(user_id, file)
    FS->>FS: _upload_file_uncommitted 預設 IMAGE_ONLY
    FS->>FS: _store_upload 驗證並落檔 見第 2 節
    FS->>DK: 寫入 uuid4hex 加副檔名
    FS->>FR: create(user_id, url, filename, file_type, purpose=attachment)
    FR->>DB: INSERT 並 flush
    alt create 失敗
        FS->>DK: _cleanup_urls_best_effort 刪除剛寫入的檔
        FS-->>EP: 重新拋出例外
    end
    FS->>DB: commit_or_cleanup 見第 3 節
    FS-->>EP: FileUploadResponse(id, url, filename)
    EP-->>C: ResponseSchema FileUploadResponse
```

- commit 由 `FileService.upload_file` 負責（透過 `commit_or_cleanup`），Repository 只 flush；此路徑沒有 Use Case。
- Redis：未使用；此 endpoint 也未注入 rate limit 依賴。
- 冪等與鎖：無；每次上傳都產生新的 uuid 檔名與新的 `FileResource`。
- 錯誤：驗證失敗拋 `BusinessError`（HTTP 400），磁碟或讀取錯誤轉 `FileStorageError`；驗證失敗時尚未落檔，不寫磁碟也不寫 DB。
- 權限：非 admin 需持有 `FILES` 模組且模組未被全域停用（`require_module` 內先檢查授權再檢查 availability）；admin 免檢。
- 本 endpoint 以 `FileUploadInput` 接收 `file`（`UploadFile`），OpenAPI 說明為「最大 10 MB」。

## 2. 上傳驗證與串流落檔（`_store_upload`）
一般上傳使用 `_IMAGE_ONLY_POLICY`（`ALLOWED_IMAGE_TYPES`），Admin 素材庫使用 `_MEDIA_LIBRARY_POLICY`（`ALLOWED_MEDIA_TYPES`）。先只讀 `_SNIFF_CHUNK_SIZE`（64 KB）做型別判定，通過才開始落檔。

```mermaid
flowchart TD
    A[收到 UploadFile] --> B{_validate_original_filename}
    B -->|空白 超過 255 字元 含控制字元| X1[BusinessError 400]
    B -->|通過| C[_ensure_upload_dir<br/>mkdir parents exist_ok]
    C -->|OSError| X2[FileStorageError]
    C --> D[_read_chunk 讀前 64 KB 檔頭]
    D --> E[sniff_media_mime<br/>先 sniff_image_mime 再 sniff_video_mime]
    E --> F{偵測型別在 policy.allowed_types}
    F -->|None 或不在名單| X3[BusinessError policy.reject_message]
    F -->|是| G{_ensure_declared_type_matches}
    G -->|宣告型別非空 非 octet-stream 且 不等於偵測型別| X4[BusinessError 內容與宣告格式不一致]
    G -->|通過| H[檔名 = uuid4 hex + _CONTENT_TYPE_EXT 對應副檔名]
    H --> I[_write_stream<br/>max_size = _max_size_for 偵測型別]
    I --> J[寫入 .檔名.uuid.tmp 暫存檔<br/>模式 xb]
    J --> K{累計大小 大於 max_size}
    K -->|是| X5[BusinessError 檔案大小超過限制]
    K -->|否| L[每塊 1 MB 邊讀邊寫]
    L --> M[flush 後 replace 為正式檔名]
    X5 --> Z[清掉暫存檔 OSError 轉 FileStorageError]
    M --> N[回傳 _StoredFile url filename file_type]
```

- 檔頭判定（`image_sniff.py`、`media_sniff.py`）：JPEG `ff d8 ff`、PNG 8 bytes 簽章、GIF87a／GIF89a、WebP（`RIFF` 加 offset 8 `WEBP`）；MP4 為 offset 4 的 `ftyp` 加 brand 白名單（major 與 compatible brands 皆檢查，掃描上限 64 bytes）；WebM 為 EBML 簽章且前 64 bytes 含 `webm` DocType。`.mov`、3gp、MKV 不在支援清單。
- 大小上限：`MAX_IMAGE_SIZE` 10 MB、`MAX_VIDEO_SIZE` 200 MB，由實際偵測型別決定（`_max_size_for`）；超過即中止並刪除暫存檔。
- 原子性：先寫 `.{name}.{uuid}.tmp` 再 `replace`；任何失敗（含取消，`BaseException`）都在 `_cleanup_path_best_effort`（`anyio.CancelScope(shield=True)`）清暫存檔，OSError 轉 `FileStorageError`，其餘例外原樣拋出。
- 原始檔名只存進 `FileResource.filename`（顯示用），實體檔名一律由伺服器產生，副檔名來自偵測型別而非 client 檔名。

## 3. commit 補償（`commit_or_cleanup`）
所有上傳／替換／worker 登記路徑在 commit 時共用。commit 被取消或失敗時，用獨立連線確認 row 是否真的落地，避免誤刪有效檔。

```mermaid
flowchart TD
    A[commit_or_cleanup file_id expected_url] --> B[session.commit]
    B -->|成功| OK[結束]
    B -->|任何 BaseException 含 CancelledError| C[進入 CancelScope shield]
    C --> D[_commit_definitely_missing<br/>獨立 AsyncSessionLocal 查 FileResource.url]
    D --> E{查詢是否成功}
    E -->|查詢失敗| F[記 warning 視為未知 保留檔案]
    E -->|成功| G{row 的 url 等於 expected_url}
    G -->|相符 交易其實已落地| H[不刪檔]
    G -->|不符或 row 不存在| I[_cleanup_urls_best_effort 刪除磁碟檔]
    F --> R[重新拋出原例外]
    H --> R
    I --> R
```

- 清理失敗只記 warning（`operation` 欄位標示來源），不遮蔽原例外。
- 此補償只涵蓋「commit 本身」失敗；commit 之前的失敗由呼叫端以 `cleanup_uncommitted_files` 補償（見第 6 節）。

## 4. 公開檔案讀取
`GET /v1/files/public/{filename}`：正式環境由 nginx 直接以 `alias /var/www/uploads/` 提供靜態檔，不經 FastAPI；FastAPI 的 `serve_file` 是同路徑的後備實作（無 `CurrentUser`，Public）。

```mermaid
flowchart TD
    A[Client GET /v1/files/public/檔名] --> B[nginx location /v1/files/public/]
    B --> C[alias /var/www/uploads/ 唯讀掛載]
    C --> D{檔案存在}
    D -->|是| E[回傳檔案<br/>Cache-Control public max-age 31536000 immutable<br/>X-Content-Type-Options nosniff]
    D -->|否| F[nginx 404]
    G[未經 nginx 直連 backend] --> H[FastAPI serve_file]
    H --> I[FileService.get_local_file_path]
    I --> J{檔名含斜線 反斜線轉換後 或為 . 或 ..}
    J -->|是| N[NotFoundError 404]
    J -->|否| K[UPLOAD_DIR resolve 後檢查仍在 upload 目錄內]
    K -->|越界或 resolve 失敗| N
    K -->|通過| L{檔案存在}
    L -->|否| N
    L -->|是| M[FileResponse]
```

- 此讀取路徑完全不查 DB、不驗證登入；安全性來自 32 位 hex 隨機檔名（`file_doc.SERVE_DESC` 稱為隱晦式安全）。
- 單一檔名限制：`get_local_file_path` 拒絕含 `/`（`\` 先換成 `/`）、`.`、`..`，再以 `resolve()` 確認落點仍在上傳目錄內；`FileService.delete_from_disk` 與 `_cleanup_urls_best_effort` 以 `url.rsplit("/", 1)[-1]` 取檔名。
- backend 容器掛載 `../../uploads:/app/uploads`（可寫），nginx 掛載 `:/var/www/uploads:ro`，備份容器掛載 `:/uploads:ro`（`deploy/docker/docker-compose-deploy.yml`）。
- 備份還原（`docs/operations/backup-and-restore.md`）要求 `file_resources.url` 的檔名在還原後的 uploads 內都存在，否則視為 recovery set 時點不一致。

## 5. Admin 素材庫上傳與管理
router 掛在 `/v1/admin/files`，整個 `admin_router` 有 `Depends(get_current_superuser)`。`AdminFileUseCase` 負責跨 feature 聚合綁定狀態，`FileService` 只管檔案生命週期。

```mermaid
sequenceDiagram
    participant A as Admin
    participant NG as nginx
    participant EP as AdminEndpoint
    participant UC as AdminFileUseCase
    participant FS as FileService
    participant FR as FileResourceRepo
    participant DB as PostgreSQL

    A->>NG: POST /v1/admin/files/upload
    Note over NG: client_max_body_size 201M<br/>App 只量檔案本體 上限 200 MB
    NG->>EP: proxy_pass backend
    EP->>UC: upload_library_file(user_id, file)
    UC->>FS: upload_library_file(user_id, file)
    FS->>FS: _upload_file_uncommitted<br/>purpose=library 與 _MEDIA_LIBRARY_POLICY
    FS->>FR: create
    FR->>DB: INSERT 並 flush
    FS->>DB: commit_or_cleanup
    FS-->>UC: FileResource
    UC->>UC: _to_read(record, bound_ids=空集合) is_bound 恆為 False
    UC-->>EP: FileResourceRead
    EP-->>A: ResponseSchema FileResourceRead

    A->>EP: PATCH /v1/admin/files/file_id body purpose
    EP->>UC: update_purpose(file_id, purpose)
    UC->>FR: get_by_id_for_update FOR UPDATE
    alt 找不到
        UC-->>EP: NotFoundError 找不到該檔案
    end
    UC->>FS: update_purpose(record, purpose)
    FS->>FR: update_instance purpose
    FS->>DB: session.commit
    UC->>UC: _collect_bound_ids 聚合引用
    UC-->>EP: FileResourceRead
```

列表 `GET /v1/admin/files/`（`FileAdminSearchParams`：`page` 預設 1、`per_page` 預設 20 最大 100、`bound_status` 為 `all／bound／orphan／library`、`keyword` 最長 100、`media_type` 為 `image／video`）：

```mermaid
flowchart TD
    A[GET /v1/admin/files/] --> B[AdminFileUseCase.list_admin_files]
    B --> C[_bound_exists_clauses<br/>note food exercise date_location image_transform_job 五個 EXISTS]
    C --> D[FileResourceRepository.paginate_admin_files]
    D --> E{bound_status}
    E -->|library| F[purpose 等於 library]
    E -->|orphan| G[不被任一 EXISTS 命中 且 purpose 不是 library]
    E -->|bound| H[任一 EXISTS 命中]
    E -->|all| I[不加綁定條件]
    D --> J[加上 keyword ilike 與 file_type startswith 媒體大類]
    J --> K[依 created_at 與 id 遞減分頁]
    K --> L{bound_status}
    L -->|bound| M[bound_ids 等於當頁全部]
    L -->|orphan| N[bound_ids 為空]
    L -->|all 或 library| O[_collect_bound_ids 逐 feature 批次查詢]
    M --> P[_to_read 組 FileResourceRead]
    N --> P
    O --> P
```

- commit：素材庫上傳與 `update_purpose` 都由 `FileService` commit；`AdminFileUseCase` 本身不 commit。列表為唯讀。
- 鎖：`update_purpose` 以 `get_by_id_for_update`（`FOR UPDATE` 加 `populate_existing`）先鎖列。
- 素材庫檔案 `purpose=library`：永不被孤兒判定與清除；系統不追蹤手動貼上的 URL（CONTEXT 的 Library Asset 定義）。
- 權限：整個 admin router 由 `get_current_superuser` 守衛；upload 額外注入 `CurrentUser` 取 `user_id`。
- Redis：未使用。

## 6. 檔案替換、引用與補償（跨 feature 使用 `FileService`）
食物／運動代表圖片的 `PATCH` 是 `FileService` 最完整的使用範例：Use Case 呼叫 `FileService` 的 `_..._uncommitted` 方法組合交易、自己補償、最後呼叫 `commit_or_cleanup`。以下以 `ManageOwnFoodItemImageUseCase._patch_public_root_image` 為例（fitness 的 `ManageOwnExerciseImageUseCase` 依 grep 命中的呼叫行看結構相同，未逐行核對）。

```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant UC as ManageOwnFoodItemImageUseCase
    participant FS as FileService
    participant FI as FoodItemRepo
    participant DK as Disk
    participant DB as PostgreSQL

    EP->>UC: patch_image(food_id, user_id, file)
    UC->>FI: get_by_id_for_update
    alt food.image_file_id 為空
        UC->>FS: _upload_file_uncommitted 新建 FileResource
        UC->>FI: update_instance image_file_id
        Note over UC: 失敗時 cleanup_uncommitted_files 後重新拋出
    else 已有圖片 原地替換
        UC->>FS: get_file_by_id_for_update 鎖列 找不到 NotFoundError
        UC->>FS: _replace_file_uncommitted 保留 ID 換 url
        FS->>DK: 寫入新檔
        Note over FS: 回傳 previous_url
    end
    UC->>FI: assign_image_to_empty_forks
    Note over UC: 失敗時 cleanup_uncommitted_files 新 url
    UC->>FS: commit_or_cleanup(id, url)
    FS->>DB: commit
    opt 有 previous_url
        UC->>FS: delete_from_disk 舊檔
    end
    UC-->>EP: FileUploadResponse
```

- commit 由 Use Case 觸發：透過 `FileService.commit_or_cleanup`（而不是 `session.commit()`），一個請求一次 commit。
- 舊檔在 commit 後才刪（`delete_from_disk`），失敗只記 warning，不中止也不拋錯。
- Fork 路徑（`_patch_own_fork_image`）：只有 `creator_id` 等於目前使用者才可改（否則 `AccessDeniedError`），並建立全新 `FileResource`，不覆寫共享檔。
- 其他引用入口：`DateLocationService._lock_image_file` 呼叫 `get_referenceable_file_for_update`（見第 8 節）。
- nginx：`PATCH /v1/(admin/)?(exercises|food-items)/{id}/image` 兩條 location 各設 `client_max_body_size 50M`。
- 權限：使用者版路由掛 `require_module(ModuleCode.FILES)`（`fitness/exercise.py`、`nutrition/food_item.py` 的 `dependencies`）；admin 版為 `CurrentSuperUser`。

## 7. 刪除、孤兒清除與殘留檔處理
FileResource 為實體刪除（`delete_by_ids`），沒有 `deleted_at` 軟刪除。有三個清理入口：Admin 單筆刪除、Admin 批次清孤兒、圖片轉換 worker 相關的殘留檔掃描。

```mermaid
sequenceDiagram
    participant A as Admin
    participant EP as AdminEndpoint
    participant UC as AdminFileUseCase
    participant FR as FileResourceRepo
    participant FS as FileService
    participant OR as 各 owning repo
    participant DK as Disk
    participant DB as PostgreSQL

    A->>EP: DELETE /v1/admin/files/file_id
    EP->>UC: delete_file(file_id, user_id=None)
    UC->>FR: get_by_id_for_update
    alt 不存在
        UC-->>EP: NotFoundError 找不到該檔案 或無權限刪除
    end
    UC->>OR: _collect_bound_ids list_referenced_file_ids x5
    alt 仍被引用
        UC-->>EP: AccessDeniedError 此檔案仍被使用中
    end
    UC->>FS: delete_file_records([record])
    FS->>FR: delete_by_ids
    FR->>DB: DELETE
    FS->>DB: session.commit
    FS->>DK: delete_from_disk 盡力刪除
    FS-->>UC: FileDeletionResult(deleted_count, failed_urls)
    UC-->>EP: True

    A->>EP: DELETE /v1/admin/files/purge-orphans
    EP->>UC: purge_orphans(user_id=None)
    UC->>FR: get_orphans created_before = now_utc 減 24 小時
    UC->>FR: get_by_ids_for_update 依 id 升冪鎖定
    UC->>OR: _collect_bound_ids 重新驗證 並排除 library
    UC->>FS: delete_file_records(仍為孤兒者)
    FS->>DB: DELETE 與 commit
    FS->>DK: delete_from_disk
    UC-->>EP: PurgeOrphansResponse(deleted_count, failed_files)
```

- commit 由 `FileService.delete_file_records` 負責：先 DELETE 再 commit，之後才刪磁碟；磁碟刪除失敗不回滾，URL 進 `failed_urls`（回應的 `failed_files`），記 warning log（`operation=delete_from_disk`），需人工清理，重試 purge 不會再選到它們（`PurgeOrphansResponse` 欄位說明）。
- 孤兒定義：`created_at` 嚴格早於 `now_utc() - ORPHAN_PURGE_GRACE`（24 小時）、`purpose != library`、且五個引用來源都沒有引用（`note_file_attachments`、food、exercise、date_location、image_transform_job）。
- 鎖與競態：初選未加鎖；`_lock_still_unbound_records` 依 id 升冪 `FOR UPDATE` 後，重新排除 library 並重驗綁定，避免與「收編為素材庫」或「新增引用」競爭（註解標 H-B08-01）；引用端（例如 `DateLocationService._lock_image_file`）先鎖 `FileResource`，與 purge 並行時由鎖決定先後。
- `purge_orphans(user_id)` 參數支援單一使用者範圍，但 admin endpoint 固定傳 `None`；`delete_file(user_id)` 同理。
- 權限：admin router 級 `get_current_superuser`；route 順序上 `/purge-orphans` 先於 `/{file_id}` 宣告。
- 使用者無自行刪除檔案的 endpoint；孤兒僅由 admin 觸發清除，未讀到排程自動 `purge_orphans`。

### 7.1 圖片轉換 worker 產出檔登記與殘留掃描
worker 不連 DB，只把結果檔寫進 uploads 並回報檔名，API 端（`ImageTransformService`）重新驗證後登記為 `FileResource`。

```mermaid
flowchart TD
    A[worker 回報 succeeded 與 output_filename] --> B[register_generated_image_uncommitted]
    B --> C{_generated_file_path 檔名符合<br/>32 位 hex + jpg png webp}
    C -->|否| X1[BusinessError worker 回報的檔名格式不正確]
    C -->|是| D[讀前 64 KB 與 stat 大小]
    D -->|FileNotFoundError| X2[NotFoundError]
    D -->|OSError| X3[FileStorageError]
    D --> E{sniff 為圖片 且 副檔名與型別相符}
    E -->|否| X4[BusinessError 不是有效的圖片格式]
    E -->|是| F{大小 大於 10 MB}
    F -->|是| X5[BusinessError 超過大小限制]
    F -->|否| G[create FileResource purpose=attachment]
    X1 --> H[ImageTransformService 捕捉 BusinessError NotFoundError FileStorageError]
    X2 --> H
    X3 --> H
    X4 --> H
    X5 --> H
    H --> I[discard_generated_file 並 Job 標記 failed 後 commit]
    G --> J[更新 Job 為 succeeded]
    J --> K[commit_or_cleanup]

    S[result_consumer 每 3600 秒] --> T[purge_unregistered_outputs]
    T --> U[purge_unregistered_generated_files<br/>min_age 24 小時]
    U --> V[thread 內 os.scandir uploads<br/>mtime 早於 cutoff]
    V --> W1[隱藏暫存檔 .hex.webp.hex.tmp 直接刪除]
    V --> W2[hex.webp 每 500 筆查 list_existing_urls]
    W2 --> Y[DB 無記錄者刪除]
```

- commit：`ImageTransformService._complete_succeeded` 內 `commit_or_cleanup` 負責；commit 前的任何失敗都 `discard_generated_file`（檔名格式不符時記 warning 並不動任何檔案）。
- 殘留掃描只處理 `[0-9a-f]{32}.webp` 與隱藏暫存檔，是 orphan purge（只看有記錄的檔）的補集；`result_consumer.py` 的 `_PURGE_INTERVAL_SECONDS = 3600.0`，失敗只記 log 不影響回寫迴圈。
- Redis：僅圖片轉換的 Stream 與 worker 相關（`XADD`、consumer group），file feature 本身不碰；`FileService` 在 `result_consumer._build_service` 中被手動組裝（無 DI）。

## 8. 使用方總覽
哪些 feature 如何透過 `FileService` 與 `FileResource` 產生關聯。「引用」指 owning feature 自己的欄位或表；`AdminFileUseCase` 用這些來源判定 `is_bound`。

```mermaid
flowchart LR
    subgraph FILE[file feature]
        FS[FileService]
        FR[(FileResource)]
    end

    subgraph NOTE[note]
        NS[NoteService]
        NA[(note_file_attachments)]
    end
    subgraph NUT[nutrition]
        NU1[ManageOwnFoodItemImageUseCase]
        NU2[ManagePublicFoodItemImageUseCase]
        FI[(FoodItem.image_file_id)]
    end
    subgraph FIT[fitness]
        FU1[ManageOwnExerciseImageUseCase]
        FU2[ManagePublicExerciseImageUseCase]
        EX[(Exercise.image_file_id)]
    end
    subgraph DI[date_invite]
        DL[DateLocationService]
        DLI[(DateLocation.image_file_id)]
    end
    subgraph IT[image_transform]
        IS[ImageTransformService]
        IJ[(ImageTransformJob source 與 result)]
    end
    subgraph ADM[use_cases/file]
        AU[AdminFileUseCase]
    end

    NS -->|get_owned_files_by_urls_for_update| FS
    NU1 -->|_upload_file_uncommitted 與 commit_or_cleanup 等| FS
    NU2 -->|_replace_file_uncommitted 與 get_file_by_id_for_update 等| FS
    FU1 --> FS
    FU2 --> FS
    DL -->|get_referenceable_file_for_update| FS
    IS -->|_upload_file_uncommitted 與 register_generated_image_uncommitted 等| FS
    AU -->|upload_library_file update_purpose delete_file_records| FS
    FS --> FR

    NS --> NA
    NU2 --> FI
    FU2 --> EX
    DL --> DLI
    IS --> IJ
    NA -. list_referenced_file_ids .-> AU
    FI -. 同上 .-> AU
    EX -. 同上 .-> AU
    DLI -. 同上 .-> AU
    IJ -. 同上 .-> AU
```

- 註：`ManageOwn*` 為 `ManagePublic*` 的子類別（nutrition 已讀到繼承宣告；fitness 對應類別的繼承關係依檔名與 grep 結果推知，見「待確認」）。
- 筆記：以 `get_owned_files_by_urls_for_update` 鎖定「本人上傳、`purpose=attachment`」的檔案（`FOR UPDATE`，依 id 升冪；排除 library），URL 由 `_NOTE_FILE_URL_PATTERN`（`{API_V1_STR}/files/public/[\w.-]+`）從內容抽出。
- 約會地點：`get_referenceable_file_for_update` 允許引用「自己上傳的檔案」或「`purpose=library` 的素材庫資產」，其他情況（含不存在）一律同一個 404，避免以 id 探測他人檔案。
- 圖片轉換：`POST /v1/image-transform` 使用 `_upload_file_uncommitted` 建立來源圖 `FileResource`，`commit_or_cleanup` 後才 `XADD` 排入 Redis Stream；結果圖走第 7.1 節。
- `FileServiceDep`（`get_file_service`）建構 `FileService(session, file_resource_repo)`，與 Service／Use Case 共用同一個 `AsyncSession`。

## 9. `FileResource.purpose` 狀態
資料來源：`FilePurpose`（`attachment`、`library`）、`FileResource.purpose` 預設值、`AdminFileUseCase.update_purpose`。「孤兒」不是儲存狀態，而是 `purpose=attachment` 且無引用時由查詢推導。

```mermaid
stateDiagram-v2
    [*] --> attachment : 一般上傳 與 worker 登記 預設
    [*] --> library : Admin POST /v1/admin/files/upload
    attachment --> library : Admin PATCH purpose=library 收編
    library --> attachment : Admin PATCH purpose=attachment
    attachment --> [*] : Admin 刪除 或 purge-orphans
    library --> [*] : Admin DELETE 單筆
    note right of attachment
        無引用且 created_at 超過 24 小時
        推導為孤兒 可被 purge-orphans 清除
    end note
    note right of library
        永不列入孤兒
        Admin 可單筆刪除
    end note
```

- 說明：`library` 狀態被 `DELETE /v1/admin/files/{file_id}` 刪除時，`_collect_bound_ids` 仍會檢查引用（`delete_file` 對兩種 purpose 同樣處理）。
- `update_purpose` 退回 `attachment` 會使檔案重新符合孤兒條件（`AdminFileUseCase.update_purpose` docstring），滿 24 小時後可被批次清除。

## 觀察（非圖）
- `app/features/file/services/file_service.py:28-29`：`MAX_IMAGE_SIZE`、`MAX_VIDEO_SIZE` 定義在 service 模組內；`app/features/file/constants.py` 只有 `ORIGINAL_FILENAME_MAX_LENGTH` 與 `PURPOSE_MAX_LENGTH`。
- `app/api/v1/docs/file_doc.py:46`：OpenAPI 範例「格式不符」文字為「僅支援上傳圖片格式 (JPG, PNG, GIF, WEBP)」，`app/features/file/services/file_service.py:88` 實際訊息為「檔案內容不是有效的圖片格式」。
- `app/features/file/repositories/file_resource_repo.py:596-601`：`delete_by_ids` 為實體 DELETE，`FileResource` 沒有 `deleted_at`（AGENTS.md 寫「Prefer soft deletion」）。
- `app/features/file/services/file_service.py:19`、`:436-453`：`FileService` 直接 import `AsyncSessionLocal` 並在 `_file_row_matches_url` 用獨立連線查詢，不透過 Repository。
- `app/features/file/services/file_service.py:270-278`：`delete_file_records` 為 public 方法且內部 `commit()`；`AdminFileUseCase.purge_orphans` 在此之前已對 DB 做讀與鎖（`app/use_cases/file/admin_file_use_case.py:100-104`），commit 落在 Service 內。
- `app/features/nutrition/use_cases/manage_public_food_item_image.py:125`、`:136`：Use Case 直接呼叫 `FileService` 的私有方法 `_upload_file_uncommitted`、`_replace_file_uncommitted`（AGENTS.md 允許 `_..._uncommitted` 供 Use Case 組合）。
- `app/api/v1/endpoints/file.py:47-53`：`POST /v1/files/upload` 未注入 rate limit 依賴；`app/api/v1/endpoints/image_transform.py:37-52` 的 `POST /v1/image-transform` 有 `ImageTransformCreateRateLimitDep`。
- `deploy/nginx/nginx.conf:601-634`：只有 `/v1/files/upload`、`/v1/admin/files/upload`、食物與運動 image PATCH 有放寬 `client_max_body_size`；`POST /v1/image-transform`（會上傳圖片）在檔案中沒有對應 location，落在 `location /`（全域 1M，`nginx.conf:562-563`）。
- `app/features/file/services/file_service.py:216-223`：worker 產出檔的圖片大小檢查使用 `MAX_IMAGE_SIZE`（10 MB），但檔案已先由 worker 寫入磁碟。
- `app/features/file/services/file_service.py:105-109`：`upload_file` 的回傳型別為 `FileUploadResponse`，欄位 `filename: str`，註解稱成功時必為非空字串（`app/features/file/schemas/file_schema.py:36-37`）；但 `FileResource.filename` 欄位為 nullable（`app/features/file/models/file_resource.py:27-31`），worker 登記路徑以 `filename=filename`（worker 產出檔名）寫入。

## 待確認
- `app/features/fitness/use_cases/manage_own_exercise_image.py`、`manage_public_exercise_image.py`：僅以 grep 讀到 `FileService` 呼叫行，未逐行讀完；圖中以 nutrition 版為例，fitness 版結構與繼承關係屬推知。
- `note_file_attachments` 與各 owning repo 的 `list_referenced_file_ids`、`file_bound_exists` 實作（note／food／exercise／date_location／image_transform_job repository）未讀，僅依 `AdminFileUseCase` 的呼叫與 `FileResourceRead.is_bound` 描述。
- 未讀 `NoteService` 內完整流程（僅讀呼叫處與 `docs/diagrams/features/note.md` 的既有描述）；筆記刪除時是否會使檔案變成孤兒、由誰清理，僅由 `purge_orphans` 邏輯推知。
- 是否有排程自動呼叫 `AdminFileUseCase.purge_orphans`：grep `app` 與 `workers` 只找到 admin endpoint 呼叫，未讀到排程，但未檢查 `deploy/` 下 cron 或外部腳本。
- `app/api/v1/docs/admin/file.py` 只讀到約前 80 行（list、delete、purge 的說明），upload 與 update purpose 的 OpenAPI 文字未讀。
- nginx 中 `/v1/files/public/` 的 `alias` 對不存在檔案的行為（是否 fallback 至 backend）：`nginx.conf` 未設 `try_files`，圖中依預設行為畫 nginx 404，未實測。
- `docs/adr/` 中未找到專屬於檔案／上傳的 ADR（僅 ADR-0008 背景 worker、ADR-0004 Cookie 認證與本流程相關），僅依檔名判斷，ADR-0008 內容未讀。
- `docs/decisions/known-design-decisions.md` 僅 grep 過，未逐條閱讀與檔案相關的條目（CONTEXT 提到 known-design §35）。
