# nutrition 功能流程

2026-10-20 補充食物目錄與 Catalog Import（第 10 節）；其餘流程保留原查讀範圍，文末觀察不代表目前待修清單。

來源檔案：
- `CONTEXT.md`、`AGENTS.md`
- `docs/adr/0002-fork-on-log-diet-food-snapshot.md`、`docs/adr/0003-public-food-wiki-edit-no-version-history.md`、`docs/adr/0007-pwa-offline-sync-full-module-rollout.md`（僅讀 Nutrition 對應列）
- `docs/adr/0012-food-vendor-category-and-catalog-import.md`、`app/features/nutrition/models/__init__.py`。
- `app/api/v1/endpoints/admin/food_vendor.py`、`food_category.py`；`app/features/nutrition/services/food_vendor_service.py`、`food_category_service.py`。
- `app/features/nutrition/use_cases/import_food_catalog.py`、`app/features/nutrition/schemas/food_import_schema.py`。
- `docs/decisions/known-design-decisions.md`（§5、§7、§9、§10、§13、§17、§24、§25）
- `app/api/v1/endpoints/nutrition/__init__.py`、`app/api/v1/endpoints/nutrition/food_item.py`、`app/api/v1/endpoints/nutrition/diet_log.py`
- `app/api/v1/endpoints/admin/food_item.py`、`app/api/v1/endpoints/admin/__init__.py`（僅讀路由掛載與 router-level 依賴）
- `app/api/v1/endpoints/insights.py`
- `app/features/nutrition/constants.py`、`app/features/nutrition/utils/`
- `app/features/nutrition/models/food_item.py`、`app/features/nutrition/models/diet_log.py`
- `app/features/nutrition/repositories/food_item_repo.py`、`app/features/nutrition/repositories/diet_log_repo.py`
- `app/features/nutrition/services/food_item_service.py`、`app/features/nutrition/services/diet_log_service.py`
- `app/features/nutrition/use_cases/manage_own_food_item_image.py`、`app/features/nutrition/use_cases/manage_public_food_item_image.py`
- `app/features/nutrition/schemas/food_item_schema.py`、`app/features/nutrition/schemas/diet_log_schema.py`、`app/features/nutrition/schemas/_decimal_types.py`、`app/features/nutrition/schemas/_validators.py`
- `app/features/file/services/file_service.py`（`commit_or_cleanup`、`get_file_by_id_for_update`、`cleanup_uncommitted_files`、`_upload_file_uncommitted`、`_replace_file_uncommitted`、`delete_from_disk`、`_store_upload`）
- `app/use_cases/dashboard/get_daily_dashboard.py`、`app/use_cases/dashboard/schemas.py`
- `app/use_cases/insights/get_energy_balance_insights.py`（僅讀 `execute`、`_load_daily_series`、`_build_consumed_maps`、`_resolve_day_consumed` 與檔頭說明）
- `app/use_cases/sync/get_sync_status_use_case.py`、`app/use_cases/file/admin_file_use_case.py`（僅讀與 FoodItem 有關的引用查詢）
- `app/api/dependencies/guards/rate_limit.py`、`app/api/dependencies/guards/permissions.py`、`app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/use_cases.py`
- `app/core/rate_limit.py`、`app/core/config.py`（僅讀 `diet_log_batch_*`）
- `app/database/postgres.py`（`get_db`、`save_to_db`）、`app/shared/base_repository.py`
- `app/shared/constants.py`（`MealType`、`SearchScope`、`DIET_LOG_BATCH_MAX_ITEMS`、`ModuleCode`）

## 概觀
- nutrition feature 包含五個 ORM 模型：`FoodItem`、`DietLog`、`FoodVendor`、`FoodCategory`、`FoodVendorItem`。Public 根項目與 Private Fork 共用 `food_items`，以 `is_public` 與 `parent_id` 區分；`DietLog` 保存 Snapshot 與 `logged_*` 營養總量；Food Vendor 經由 `FoodVendorItem` 與 FoodItem 多對多關聯，Food Category 獨立分類。
- `FoodItem` 與 `DietLog` 都帶 `SyncUUIDMixin` 的 `client_uuid`（離線同步冪等鍵）與 `SoftDeleteMixin`；PWA 以 `GET /sync` 依 `updated_at` 游標拉取異動（含已刪除）。
- 一般路由分兩組：`/food-items` 掛 `require_module(ModuleCode.FOOD_LIB)`，`/diet-logs` 掛 `require_module(ModuleCode.DIET_LOG)`；圖片端點另加 `FILES`，儀表板端點另加 `BODY_METRIC`。Admin 的 `/admin/food-items`、`/admin/food-vendors`、`/admin/food-categories` 由 `admin_router` 的 `get_current_superuser` 守衛。
- 圖片管理由兩個 Use Case 負責（`ManagePublicFoodItemImageUseCase`、繼承它的 `ManageOwnFoodItemImageUseCase`），與 `FileService` 互動；Catalog Import 由 `ImportFoodCatalogUseCase` commit 一次；一般 CRUD 的寫入由對應 Service commit，Repository 只 flush。
- Redis 在本 feature 僅用於 `DietLogBatchRateLimitDep`（sliding window）與 `require_module` 內的模組全域開關檢查；未讀到 nutrition 自己直接使用 Redis。
- 跨 feature 聚合（每日 dashboard、能量平衡、sync status、Admin 檔案綁定）在 `app/use_cases/` 內以唯讀方式呼叫 `DietLogRepository`／`FoodItemRepository`。

## 1. 建立食物（POST /v1/food-items/）
`POST /v1/food-items/`（`FoodCreate`，router 掛 `FOOD_LIB`）。ADR-0002／`create_food` 的規則是「使用者手打的食物一律回傳自己的私人 Fork」：名稱與品牌撞到既有 active Public 根項目就直接 Fork 它，否則先建立 Public 根項目再 Fork。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant FS as FoodItemService
    participant FR as FoodItemRepository
    participant FK as fork_food_item
    participant DB as PostgreSQL

    C->>EP: POST food-items FoodCreate
    EP->>FS: create_food user_id obj_in
    FS->>FR: get_by_user_and_client_uuid
    alt 已有相同 client_uuid 含已刪除列
        FR-->>FS: 既有 FoodItem
        FS-->>C: FoodRead 不再寫入
    end
    FS->>FR: get_public_by_name_and_brand
    alt 已有 active Public 根項目
        FS->>FS: _fork_public_with_own_nutrients 詳見圖 2
    else 沒有同名同品牌根項目
        FS->>FS: normalize_food_nutrients
        Note over FS: is_public True parent_id None<br/>client_uuid 用新產生的 uuid4
        FS->>DB: begin_nested 後 FoodItemRepository.create
        alt 唯一索引 IntegrityError
            FS->>FR: 重查 client_uuid 再重查同名同品牌
            Note over FS: 都找不到則拋 ConflictError
        end
        FS->>FK: fork_food_item 帶 client_uuid
        FS->>FR: get_read_by_id_fresh 重新載入含 image_file
        FS->>DB: session.commit 唯一一次
    end
    FS-->>EP: FoodRead 私人 Fork
    EP-->>C: ResponseSchema FoodRead
```

- commit 由 `FoodItemService` 負責（`create_food` 或 `_fork_public_with_own_nutrients` 內各一次，兩條分支互斥）；Repository 只 flush。
- 冪等：`get_by_user_and_client_uuid` 依 `creator_id` + `client_uuid` 查詢，刻意包含已刪除列（回傳 tombstone，見 known-design §17）；必須排在名稱／品牌查詢之前。新建根項目使用隨機 `client_uuid`，把使用者送出的 `client_uuid` 留給 Fork，離線重送才會直接命中 Fork。
- 鎖與併發：根項目 INSERT 包在 `begin_nested()`；資料庫層以 `uq_food_public_root_active`（`lower(name)`、`lower(COALESCE(brand,''))`，條件 `parent_id IS NULL AND is_public IS TRUE AND deleted_at IS NULL`）為最終防線。`DatabaseError.__cause__` 為 `IntegrityError` 時走 race 復原分支，仍找不到才拋 `ConflictError`（訊息 `_DUPLICATE_FOOD_MESSAGE`）。
- 精度：`normalize_food_nutrients` 逐欄位 `decimal_round(to_decimal(...), places)`（calories 1 位、macros 2 位、sodium 0 位、serving 2 位）；schema 層的 Annotated alias 先行四捨五入並檢查 Numeric 容量。
- 回應序列化前以 `get_read_by_id_fresh`（`populate_existing` + `joinedload(image_file)`）重查，避免 `lazy="raise"` 的 `image_file` 造成 500（M-NUT-01）。
- Redis：未使用；此端點無額外 rate limit。

## 2. Fork 判斷與去重（fork_food_item）
`app/features/nutrition/utils/food_item_utils.py::fork_food_item` 由 `FoodItemService`（建立食物）與 `DietLogService`（建立飲食紀錄）共用，確保「實際使用的一定是自己的私人 Fork」。

```mermaid
flowchart TD
    A[fork_food_item food_id user_id] --> B[get_by_id_for_update 鎖定來源食物]
    B --> C{來源存在且未刪除}
    C -- 否 --> E1[NotFoundError]
    C -- 是 --> D{is_public}
    D -- 否 私人 --> F{creator_id 等於 user_id}
    F -- 否 --> E2[AccessDeniedError]
    F -- 是 --> R1[直接回傳該私人食物 自建或既有 Fork]
    D -- 是 公開 --> G[get_forked_item_for_update<br/>creator_id 加 parent_id 加 未刪除 加鎖]
    G --> H{已有 active Fork}
    H -- 是 --> R2[回傳既有 Fork]
    H -- 否 --> I[_build_fork_data<br/>複製資料表欄位 含 image_file_id]
    I --> J[覆寫 creator_id last_editor_id parent_id<br/>is_public False client_uuid]
    J --> K[begin_nested 內 FoodItemRepository.create]
    K --> L{IntegrityError}
    L -- 否 --> R3[回傳新 Fork]
    L -- 是 --> M[重查 get_forked_item_for_update]
    M --> N{找到既有 Fork}
    N -- 是 --> R2
    N -- 否 --> E3[重新拋出 DatabaseError]
```

- `_build_fork_data` 以 `inspect(FoodItem).columns` 複製資料表欄位，排除 `id`、`creator_id`、`last_editor_id`、`parent_id`、`is_public`、`created_at`、`updated_at`、`deleted_at`、`client_uuid`；`image_file_id` 刻意隨來源複製，Fork 與 Public 根項目共用同一個 `FileResource`（Catalog Representative Image 的 shared-live 例外）。
- 資料庫去重：`uq_food_fork`（`creator_id`, `parent_id`，條件 `parent_id IS NOT NULL`，見 `models/food_item.py` 的 `__table_args__`）；Fast pre-check 為 `get_forked_item_for_update`。`Fork` 只重用 active（`deleted_at IS NULL`）的列。
- `fork_food_item` 自己不 commit，只 flush；交易邊界由呼叫端決定。
- 錯誤：`NotFoundError`、`AccessDeniedError`（IDOR：他人私人食物）、`DatabaseError`。

### 2.1 撞名分支（_fork_public_with_own_nutrients）
```mermaid
sequenceDiagram
    participant FS as FoodItemService
    participant FR as FoodItemRepository
    participant FK as fork_food_item
    participant DB as PostgreSQL

    FS->>FR: get_by_id_for_update 鎖 Public 根項目
    FS->>FR: get_by_user_and_client_uuid 再查一次
    alt 等鎖期間已有同 key 重送完成
        FR-->>FS: 既有 Fork
        Note over FS: 直接回傳 不用本次 payload 覆寫 L-042
    else 尚無
        FS->>FK: fork_food_item 帶 client_uuid
        FS->>FR: update_instance 覆寫營養素與業務欄位
        Note over FS: exclude name brand client_uuid<br/>先 normalize_food_nutrients
        FS->>FR: get_read_by_id_fresh
        FS->>DB: session.commit
    end
```

- 使用者送出的營養素會覆寫 Fork（分支的意義是讓使用者版本可與公開版分道揚鑣），`name`／`brand`／`client_uuid` 不覆寫；Public 根項目本身不被改動。

## 3. 食物更新、刪除與 FoodItem 生命週期
`PATCH /v1/food-items/{food_id}`（Wiki 式編輯）、`DELETE /v1/food-items/{food_id}`，`FOOD_LIB` 守衛，皆注入 `CurrentUser`。

```mermaid
flowchart TD
    subgraph U[PATCH update_food]
        U1[get_read_by_id_for_update 鎖列並預載 image_file] --> U2{存在}
        U2 -- 否 --> UE1[NotFoundError]
        U2 -- 是 --> U3{非公開且 creator_id 不是本人}
        U3 -- 是 --> UE2[AccessDeniedError]
        U3 -- 否 --> U4[model_dump exclude_unset 再 normalize_food_nutrients]
        U4 --> U5[只保留與現值不同的欄位]
        U5 --> U6{沒有實際變更}
        U6 -- 是 --> U7[直接回傳 不 commit]
        U6 -- 否 --> U8{改 name 或 brand 且為公開項目}
        U8 -- 是 --> U9[is_food_exists exclude_id 重複檢查]
        U9 -- 重複 --> UE3[ConflictError]
        U8 -- 否 --> U10[寫入 last_editor_id 並 update_instance]
        U9 -- 不重複 --> U10
        U10 --> U11{IntegrityError}
        U11 -- 是 --> UE3
        U11 -- 否 --> U12[commit]
    end
    subgraph D[DELETE delete_food]
        D1[get_by_id_for_update] --> D2{存在}
        D2 -- 否 --> DE1[NotFoundError]
        D2 -- 是 --> D3{creator_id 是本人}
        D3 -- 否 --> D4{公開根項目且操作者是 admin}
        D4 -- 否 --> DE2[AccessDeniedError]
        D3 -- 是 --> D5{is_public 且 has_forks}
        D4 -- 是 --> D5
        D5 -- 是 --> D6[soft_delete 並明確更新 updated_at]
        D5 -- 否 --> D7[FoodItemRepository.delete 硬刪除]
        D7 --> D8{IntegrityError}
        D8 -- 是 --> D9[rollback 後 repo.soft_delete]
        D8 -- 否 --> D10[commit]
        D6 --> D10
        D9 --> D10
    end
```

```mermaid
stateDiagram-v2
    [*] --> PublicRoot : 建立 無同名同品牌根項目
    PublicRoot --> PrivateFork : 使用者建立食物撞名 或 建立 DietLog 引用
    [*] --> PrivateFork : fork_food_item 建立
    PublicRoot --> PublicRoot : 任一 FOOD_LIB 使用者 PATCH Wiki 編輯
    PrivateFork --> PrivateFork : 本人 PATCH 不受根項目編輯影響
    PublicRoot --> Tombstone : 刪除 且仍有 Fork 軟刪除
    PublicRoot --> [*] : 刪除 且無 Fork 硬刪除
    PrivateFork --> [*] : 本人刪除 硬刪除
    PrivateFork --> Tombstone : 硬刪除遇 IntegrityError 改軟刪除
    Tombstone --> [*]
```

- commit 由 `FoodItemService` 負責；刪除分支在 `IntegrityError` 時先 `session.rollback()` 再走 repo 軟刪除，最後才 commit。
- 權限：PATCH 只擋「非公開且非建立者」，公開項目任何有 `FOOD_LIB` 的使用者可改（ADR-0003，`last_editor_id` 為唯一稽核軌跡，`creator_id` 不變）；DELETE 限建立者，或 Admin 刪除 Public 根項目。
- 鎖：PATCH 用 `with_for_update(of=self.model)`（避免對 outer join 的 nullable 側上鎖），DELETE 用 `get_by_id_for_update`。
- 冪等／同步：軟刪除與軟刪除路徑都明確寫 `updated_at`，讓 PWA `sync` 游標不會漏掉刪除。
- `DietLog.food_item_id` 是 `ondelete="SET NULL"`；`FoodItem.parent_id` 是 `ondelete="RESTRICT"`（`models/food_item.py`、`models/diet_log.py` 的欄位定義），所以有 Fork 的 Public 根項目不能被硬刪除，改軟刪除保留 lineage。

## 4. 建立飲食紀錄：單筆與批次
`POST /v1/diet-logs/`（單筆，`DietLogCreate`）與 `POST /v1/diet-logs/batch`（`DietLogBatchCreate.items`，1 到 100 筆，另注入 `DietLogBatchRateLimitDep`）。router 掛 `DIET_LOG`。

```mermaid
sequenceDiagram
    participant C as Client
    participant RL as BatchRateLimit
    participant EP as Endpoint
    participant DS as DietLogService
    participant DR as DietLogRepository
    participant FK as fork_food_item
    participant DB as PostgreSQL

    C->>RL: POST diet-logs batch
    Note over RL: Redis sliding window<br/>超限或 Redis 異常 RateLimitError
    RL->>EP: 通過
    EP->>DS: create_logs_batch user_id items
    loop 每個 item
        DS->>DR: get_by_user_and_client_uuid
        alt 已存在 含已刪除列
            DR-->>DS: 既有 DietLog 略過此筆
        else 不存在
            DS->>DB: begin_nested 開始
            DS->>FK: fork_food_item food_item_id user_id
            DS->>DS: _build_log_data 份數 round 與 Snapshot
            DS->>DS: _calculate_nutrients 與 _round_and_validate_logged_nutrients
            DS->>DR: create 並 flush
            Note over DS,DB: IntegrityError 時 SAVEPOINT 回滾<br/>Fork 一併撤銷 再回傳 client_uuid 既有列 L-044
        end
    end
    DS->>DB: session.commit 整批一次
    DS-->>EP: list DietLogRead
    EP-->>C: ResponseSchema list DietLogRead
```

單筆 `create_log` 走相同的 `_prepare_log_data`，再 `commit()` 一次；不經過 rate limit。

```mermaid
flowchart TD
    A[_build_log_data] --> B[rounded_count = decimal_round to_decimal serving_count PLACES_SERVING]
    B --> C[record_at 未填則 now_utc]
    C --> D[Snapshot 名稱 品牌 單位取自 Fork]
    D --> E[_calculate_nutrients<br/>Fork 每份營養值 乘 rounded_count 全程 Decimal]
    E --> F[round_logged_nutrients<br/>calories 1 位 macros 2 位 sodium 0 位]
    F --> G{nutrition_numeric_fits 各欄位容量}
    G -- 超出 --> H[BusinessError 攝取份數使營養素總量超出可儲存範圍]
    G -- 通過 --> I[寫入 DietLog logged_calories protein fat carbs sodium]
```

- commit 由 `DietLogService` 負責（`create_log`、`create_logs_batch` 各一次），沒有 Use Case；`_prepare_log_data` 只 flush，供單筆與批次共用。批次為單一原子操作：任一筆拋例外即向外傳播，由 `get_db()` 的 `except` 分支 rollback。
- 離線同步冪等：`client_uuid`（`ClientUuid`，預設 `uuid4`）owner-scoped 查詢在 Fork 之前，冪等重送不再跑 Fork 判斷；`diet_logs` 除 `client_uuid` 外沒有其他唯一約束，因此 `IntegrityError` 只當作 race，重查 `client_uuid` 找到就回傳，找不到則重新拋出。
- 鎖：`fork_food_item` 內對來源食物與既有 Fork 皆 `FOR UPDATE`，避免 Snapshot 讀到並行編輯中的欄位。
- Rate limit：`DietLogBatchRateLimitDep` 使用 `settings.RATE_LIMIT.diet_log_batch_times`（預設 30）／`diet_log_batch_seconds`（預設 60）；Redis key 為 `rate_limit:{scope}:{ip}`，此依賴未指定 `bucket`，因此 scope 為 request path；Redis 異常時 fail-closed 拋 `RateLimitError`。
- 批次上限 `DIET_LOG_BATCH_MAX_ITEMS = 100`（`shared/constants.py`），由 `DietLogBatchCreate.items` 的 `min_length=1`／`max_length` 驗證。known-design §24 記錄此上限與逐筆 Fork 迴圈為刻意取捨。
- 錯誤：`NotFoundError`（食物不存在）、`AccessDeniedError`（他人私人食物）、`BusinessError`（營養素超出容量）、`DatabaseError`。

## 5. 更新與刪除飲食紀錄
`PATCH /v1/diet-logs/{log_id}`（`DietLogUpdate`）、`DELETE /v1/diet-logs/{log_id}`。

```mermaid
flowchart TD
    A[update_log log_id current_user obj_in] --> B[diet_log_repo.get_by_id]
    B --> C{存在}
    C -- 否 --> E1[NotFoundError]
    C -- 是 --> D{log.user_id 等於 current_user}
    D -- 否 --> E2[AccessDeniedError]
    D -- 是 --> F[obj_in.model_dump exclude_unset]
    F --> G{serving_count 有帶且與現值不同}
    G -- 否 --> M[diet_log_repo.update]
    G -- 是 --> H[new_count = decimal_round to_decimal serving_count PLACES_SERVING]
    H --> I{log.food_item_id 不是 None}
    I -- 是 --> J[_get_authorized_food 依 food_item_id 顯式查詢]
    J --> K[_calculate_nutrients new_count food 以目前食物數值重算]
    I -- 否 --> L[以 new_count 除以舊 serving_count 的 ratio 縮放既有 logged_* 再 round 並檢查容量]
    K --> M
    L --> M
    M --> N{update 回傳 None}
    N -- 是 --> E3[NotFoundError]
    N -- 否 --> O[session.commit 並回傳 DietLogRead]
```

- 刪除：`delete_log` 先 `get_by_id`，比對 `log.user_id`（不符 `AccessDeniedError`），`soft_delete` 後 commit；`soft_delete` 同時更新 `updated_at`，讓 PWA sync 得以傳播 tombstone。
- `DietLogUpdate` 的 `strip_explicit_null_patch_fields` 把 `serving_count: null` 視為未帶（known-design §13），`meal_type`、`record_at` 明確為 null 會被 `reject_explicit_null_fields` 拒絕。
- 未帶 `serving_count` 的 PATCH（只改 `meal_type` 或 `record_at`）不重算營養素。
- commit 由 `DietLogService` 負責；未讀到 PATCH 對 `client_uuid` 的處理（schema 無此欄位）。

## 6. 食物搜尋、列表與 PWA 同步
`GET /v1/food-items/`（`FoodSearchParams`：`keyword`、`scope`、`page`、`per_page`≤100、`sort_by`、`order`）與 `GET /v1/food-items/sync`（`FoodSyncParams`）。`GET /v1/food-items/{food_id}` 單筆讀取走 `_get_authorized_food`。

```mermaid
flowchart TD
    A[FoodItemRepository.search_foods] --> B[where deleted_at IS NULL]
    B --> C{scope}
    C -- MINE --> D[我的私人項目<br/>加 我建立且尚未被我 Fork 的公開根項目]
    C -- SMART --> E[我的私人項目<br/>加 公開項目 排除 id 在我的 Fork parent_id 集合內者]
    C -- ALL 預設 --> F[所有公開項目 加 我的私人項目 不排除已 Fork]
    D --> G[keyword 對 name 與 brand 做 ilike]
    E --> G
    F --> G
    G --> H[order_by 自己建立者優先 再依 sort_by 再 updated_at 再 id]
    H --> I[_paginate 並預載 image_file]
```

- 已 Fork 的判斷來源是 `_get_forked_parent_ids`：`creator_id == user_id AND parent_id IS NOT NULL AND deleted_at IS NULL` 的 `parent_id` 子查詢；MINE 與 SMART 都用它排除「我已經 Fork 過」的公開來源，ALL 是單純聯集（`CONTEXT.md` 的 SearchScope 定義一致）。
- `sort_by` 由 schema 的 `Literal` 限制欄位；列表預設每頁 20、上限 100。
- Redis：未使用；無 commit（唯讀）。

同步端點：

```mermaid
sequenceDiagram
    participant C as PWA
    participant EP as Endpoint
    participant FS as FoodItemService
    participant FR as FoodItemRepository

    C->>EP: GET food-items sync since after_id page per_page
    EP->>FS: sync_foods user_id params
    FS->>FR: list_changed_since
    Note over FR: 條件 is_public True 或 creator_id 等於本人<br/>不套用 deleted_at 過濾<br/>after_id 有帶時改 updated_at 與 id 的 keyset
    FR-->>FS: PaginationResult FoodItem
    FS-->>EP: PageData FoodSyncRead 含 deleted_at
    EP-->>C: PageResponseSchema FoodSyncRead
```

- `GET /v1/diet-logs/sync` 為同構流程，條件為 `user_id == 本人`（`DietLogRepository.list_changed_since`）。`per_page` 預設 100、上限 200；`since` 與 `after_id` 的組合由 `validate_sync_cursor` 驗證。
- 兩個 Repository 都提供 `get_latest_updated_at`，供 `GetSyncStatusUseCase` 彙總（見第 9 節）。

## 7. 食物代表圖片管理
兩個入口共用 `ManagePublicFoodItemImageUseCase` 的私有方法：
- 一般使用者 `PATCH /v1/food-items/{food_id}/image`（`FOOD_LIB` 加 endpoint 裝飾器上的 `FILES`）→ `ManageOwnFoodItemImageUseCase.patch_image`。
- Admin `PATCH /v1/admin/food-items/{food_id}/image` → `ManagePublicFoodItemImageUseCase.patch_image`；`POST /v1/admin/food-items/{food_id}/image/sync-forks` → `sync_empty_forks`。

### 7.1 一般使用者上傳
```mermaid
flowchart TD
    A[ManageOwnFoodItemImageUseCase.patch_image] --> B[food_item_repo.get_by_id_for_update]
    B --> C{存在}
    C -- 否 --> E1[NotFoundError]
    C -- 是 --> D{parent_id 是 None}
    D -- 是 Public 根項目 --> P1[_validate_public_root]
    P1 --> P2{image_file_id 是 None}
    P2 -- 是 --> P3[_attach_new_image_uncommitted<br/>FileService._upload_file_uncommitted 再 update_instance image_file_id]
    P2 -- 否 --> P4[_replace_image_uncommitted<br/>get_file_by_id_for_update 鎖 FileResource 再 _replace_file_uncommitted]
    P3 --> P5[assign_image_to_empty_forks 同交易補上圖片為空的直接 Fork]
    P4 --> P5
    P5 -- 例外 --> P6[cleanup_uncommitted_files 後重新拋出]
    P5 --> P7[FileService.commit_or_cleanup]
    P7 --> P8[有舊 URL 才 delete_from_disk]
    D -- 否 Fork --> F1{creator_id 等於 user_id}
    F1 -- 否 --> E2[AccessDeniedError 含 Admin]
    F1 -- 是 --> F2[_attach_new_image_uncommitted 全新 FileResource]
    F2 --> F3[commit_or_cleanup]
```

### 7.2 Admin 上傳與同步
```mermaid
sequenceDiagram
    participant A as Admin
    participant EP as AdminEndpoint
    participant UC as ManagePublicFoodItemImageUseCase
    participant FR as FoodItemRepository
    participant FL as FileService
    participant DB as PostgreSQL

    A->>EP: PATCH admin food-items id image
    EP->>UC: patch_image food_id admin_user_id file
    UC->>FR: get_by_id_for_update 並 _validate_public_root
    alt image_file_id 為 None
        UC->>FL: _upload_file_uncommitted
        UC->>FR: update_instance image_file_id
        UC->>FL: commit_or_cleanup
    else 已有圖片
        UC->>FL: get_file_by_id_for_update
        UC->>FL: _replace_file_uncommitted 保留 FileResource ID
        UC->>FL: commit_or_cleanup
        UC->>FL: delete_from_disk 舊 URL
    end
    UC-->>EP: FileUploadResponse
    A->>EP: POST admin food-items id image sync-forks
    EP->>UC: sync_empty_forks food_id
    UC->>FR: get_by_id 並 _validate_public_root
    UC->>FR: assign_image_to_empty_forks
    UC->>DB: session.commit
    UC-->>EP: FoodImageSyncResult updated_count
```

- commit：`patch_image` 的 commit 由 `FileService.commit_or_cleanup` 執行（Use Case 不直接呼叫 `session.commit()`）；`sync_empty_forks` 由 Use Case 自己 `session.commit()`；Repository 只 flush（`assign_image_to_empty_forks` 呼叫 `_save_to_db`）。
- 鎖順序：先 `get_by_id_for_update` 鎖 FoodItem 根項目，再 `get_file_by_id_for_update` 鎖 `FileResource`（known-design §25：所有替換 caller 皆為 root 到 file 的順序）。
- 補償：新檔寫入磁碟後若 DB 步驟失敗，走 `cleanup_uncommitted_files`；`commit_or_cleanup` 在 commit 例外（含取消）時以獨立連線確認 URL 是否已落地，未落地才清除磁碟檔；舊檔在 commit 成功後才 `delete_from_disk`，失敗只記 warning，不中止。
- `FileService._store_upload` 驗證檔頭 sniff 與宣告 MIME、限制大小；不合則拋 `BusinessError`。
- 權限：一般端點要求 `FOOD_LIB` + `FILES`；任何有權限的使用者可替換 Public 根項目圖片（Wiki 式）；Fork 圖片僅建立者可改（`AccessDeniedError`）；Admin 端點在 `admin_router` 上由 `get_current_superuser` 守衛。
- `_validate_public_root`：不存在 `NotFoundError`；非 Public 根項目 `BusinessError`（僅 Admin 入口與 `sync_empty_forks`、一般入口的 Public 分支會走到）。`sync_empty_forks` 在根項目未設圖片時拋 `BusinessError`。
- 圖片被引用的檢查：`FoodItemRepository.list_referenced_file_ids` 與 `file_bound_exists` 提供 `AdminFileUseCase` 判斷孤兒檔案，圖片欄位為 `image_file_id`（`ondelete="SET NULL"`）。

## 8. 飲食統計、分析與每日儀表板
- `GET /v1/diet-logs/summary`（`DietLogSummaryParams`，分頁）→ `DietLogService.get_daily_summary`。
- `GET /v1/diet-logs/analytics`（`DietLogAnalyticsParams`，區間上限 365 曆日，不分頁）→ `DietLogService.get_diet_log_analytics`。
- `GET /v1/diet-logs/dashboard`（router `DIET_LOG` 加 endpoint `BODY_METRIC`）→ `GetDailyDashboardUseCase.execute`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as GetDailyDashboardUseCase
    participant DR as DietLogRepository
    participant BR as BodyMetricLogRepository
    participant UR as UserRepository

    C->>EP: GET diet-logs dashboard target_date
    EP->>UC: execute user_id target_date
    UC->>DR: get_logs_by_date 台北曆日 排除已刪除
    DR-->>UC: list DietLog
    UC->>BR: get_latest_log before_date
    UC->>UR: get_with_profile_by_id
    UC->>UC: DietLogRead.model_validate 每筆
    UC->>UC: _build_meal_groups 依 meal_type 分組
    UC->>UC: _build_macro_ratio 蛋白質乘4 脂肪乘9 碳水乘4
    alt 有體態快照且 calorie_target_from_snapshot 不是 None
        UC->>UC: _build_nutrition_target_comparison
    end
    UC-->>EP: DailyDietDashboard
    EP-->>C: ResponseSchema DailyDietDashboard
```

- 全部為唯讀，沒有 commit；三個 Repository 依序 `await`，不共用 session 並行。
- 日期：`DietLogRepository._record_tpe_calendar_date()` 使用 `timestamptz_to_tpe_calendar_date(record_at)`，讓分組與 `target_date` 都以台北曆日為準。
- 精度：dashboard 與分析全程 `to_decimal`／`decimal_round`；只有 `MacroRatio` 的百分比與 `log_coverage_ratio` 在最後輸出時轉 `float`（顯示用途）。Repository 的每日加總以 SQL `func.round(sum, n)` 後再 `decimal_round` 轉回 Decimal。
- 目標熱量來源：`calorie_target_from_snapshot(latest_metric.target_calories, latest_metric.tdee)`；蛋白質／脂肪／碳水目標比例取 `profile.protein_ratio`／`fat_ratio`／`carbs_ratio`，無 profile 時預設 20／30／50。
- 權限：cross-module aggregate 需同時持有 `DIET_LOG` 與 `BODY_METRIC`（known-design §9）；未讀到 use case 內重新查詢 Module。

## 9. 能量平衡、同步狀態與 Admin 檔案聚合中的 nutrition 資料提供
```mermaid
sequenceDiagram
    participant C as Client
    participant EP as InsightsEndpoint
    participant UC as GetEnergyBalanceInsightsUseCase
    participant DR as DietLogRepository
    participant BR as BodyMetricLogRepository

    C->>EP: GET insights energy-balance
    Note over EP: router 掛 DIET_LOG 與 BODY_METRIC
    EP->>UC: execute user_id params
    UC->>BR: list_logs_in_range_asc 與 list_logs_up_to_asc
    UC->>DR: get_daily_summary_rows 有效起日到迄日
    DR-->>UC: list DietDailySummaryRow
    UC->>UC: _build_consumed_maps 日期對應 total_calories 與平均
    UC->>UC: _resolve_day_consumed RECORDED 或 IMPUTED
    UC-->>EP: EnergyBalanceInsightsResponse
    EP-->>C: ResponseSchema
```

- nutrition 這一側只提供 `DietLogRepository.get_daily_summary_rows`：以 `_daily_summary_grouped_select` 依台北曆日 `GROUP BY`，回傳 `DietDailySummaryRow`（`total_calories`、`total_protein`、`total_fat`、`total_carbohydrates`、`total_sodium`、`record_count`），已排除軟刪除紀錄。該 Select 與 `get_daily_summaries_paginated` 共用。
- 能量平衡使用 `total_calories` 作為當日攝取（`consumed`）：有紀錄日標記 `ConsumedSource.RECORDED`，無紀錄日在有平均值且有目標熱量時以平均攝取補值（`IMPUTED`）。其餘體重推估與 LOCF 屬 health／user 的計算，本文件不展開。
- 純計算、不寫入資料庫，沒有 commit，也沒有使用 Redis。
- `GetSyncStatusUseCase` 對啟用的 `ModuleCode.FOOD_LIB`、`ModuleCode.DIET_LOG` 各呼叫 `FoodItemRepository.get_latest_updated_at`／`DietLogRepository.get_latest_updated_at`，供前端判斷是否需要拉取。
- `AdminFileUseCase` 使用 `FoodItemRepository.list_referenced_file_ids` 與 `file_bound_exists` 判斷圖片綁定（孤兒判定）。

## 10. Food Vendor／Food Category 與 Catalog Import

Admin 維護 Food Vendor 與 Food Category；新增、修改與刪除的實際寫入由各自 Service commit。仍有食物引用時不能刪除，可改為停用；名稱異動會更新關聯食物的時間戳，讓增量同步取得新的顯示資料。

`POST /v1/admin/food-items/import` 接受單一廠商、最多 500 筆的正規化 JSON，由 `ImportFoodCatalogUseCase` 預檢全部項目後才寫入。廠商原始格式先在離線腳本轉換，API 不解析原始爬蟲資料。

```mermaid
sequenceDiagram
    participant A as Admin
    participant EP as Admin FoodItem Endpoint
    participant UC as ImportFoodCatalogUseCase
    participant RP as Nutrition Repositories
    participant DB as PostgreSQL

    A->>EP: POST food-items/import
    EP->>EP: CurrentSuperUser 與 FoodImportRequest 驗證
    EP->>UC: execute admin_user_id request
    UC->>RP: 取得啟用廠商與分類，批次載入商品及連結候選
    UC->>UC: plan_import，先規劃每筆結果
    opt 選用 update_forks 且有公開欄位變更
        UC->>RP: 批次載入既有 Fork
        UC->>UC: 規劃仍等於更新前公開值的欄位
    end
    alt dry_run=true
        UC-->>EP: 回報 created linked updated skipped failed，不寫入
    else 正式匯入且有預檢失敗
        UC-->>EP: BusinessError，附逐筆報告，整批不寫入
    else 正式匯入且預檢通過
        UC->>RP: 批次建立公開食物、廠商關聯與欄位更新
        RP->>DB: flush
        UC->>DB: session.commit，唯一一次
        UC-->>EP: FoodImportResult
    end
```

- 商品身分由 Food Vendor 與 Vendor Product Code 決定；人工確認相同商品後，可用 `link_to_food_item_id` 連到既有公開根項目。匯入直接管理公開根項目，不走使用者手打食物的自動 Fork 流程。
- 預檢與正式寫入之間仍可能有並行變更；唯一性衝突回 409，該批回滾，試跑成功不保證稍後的正式匯入必定成功。
- `update_forks` 是明確選用的欄位更新例外，不新增或替換 Fork 的廠商關聯，也不改 DietLog Snapshot；選項與欄位規則見 [ADR-0012](../../adr/0012-food-vendor-category-and-catalog-import.md)。
- 首次匯入及正式區商品連結核對見 [食物目錄操作清單](../../operations/release-food-vendor-catalog.md)；本輪沒有實際匯入或驗收正式資料。

## 觀察（非圖）
- `app/features/nutrition/services/food_item_service.py:140`、`:150`：私有方法 `_serialize_forked`、`_apply_own_nutrients` 位於公開方法 `update_food`（`:159`）之前，未在類別底部；AGENTS.md 規定 private 方法放在最後。
- `app/api/v1/endpoints/nutrition/diet_log.py:29-31`：檔內只有一個 guarded `APIRouter`（`:32`），卻有 75 字元三行邊界註解；AGENTS.md 註明「One guarded `APIRouter`：Omit」。
- `app/api/v1/endpoints/nutrition/diet_log.py:172`、`app/api/v1/endpoints/nutrition/food_item.py:121`：在單一 endpoint decorator 上疊加 `dependencies=[Depends(require_module(...))]`；known-design §9 寫到「CRUD 與 aggregate 路由需要不同守衛時使用 sub-router，不要在 endpoint decorator 上疊加」。
- `app/features/nutrition/schemas/food_item_schema.py:27`：`FoodSearchParams.keyword` 沒有 `max_length`；AGENTS.md 要求字串定義 `min_length` 與 `max_length`。同檔 `AdminFoodSearchParams.keyword`（`:65-70`）有 `max_length=100`。
- `app/features/nutrition/services/diet_log_service.py:54-61`、`:212-234`：`create_logs_batch` 迴圈內對每個 item 執行冪等查詢與 `fork_food_item`（多筆查詢）；AGENTS.md 有「Never query in a loop」，known-design §24 記錄此為刻意保留（上限 100 筆與 rate limit）。
- `app/features/nutrition/repositories/diet_log_repo.py:167-171`、`:197-201`：`decimal_round`／`_sum_rounded` 使用 `1`、`2`、`0` 字面值，未使用 `features/nutrition/constants.py` 的 `PLACES_CALORIES`、`PLACES_MACROS`、`PLACES_SODIUM`；AGENTS.md 規定同檔兩處以上使用同一精度應抽成常數。同樣情形亦見 `app/features/nutrition/services/diet_log_service.py:323`、`:329`（字面值 `2`），以及 `app/use_cases/dashboard/get_daily_dashboard.py:102-107`、`:114-117`（字面值 `2`、`1`，並以字面值 `4`、`9` 作為熱量係數）。
- `app/features/nutrition/use_cases/manage_own_food_item_image.py:19-24` 覆寫父類別 `patch_image`（`manage_public_food_item_image.py:24`），簽章由 `admin_user_id` 改為 `user_id`（參數名稱不同）。
- `app/features/nutrition/services/diet_log_service.py:118-120` 呼叫 `_get_authorized_food`（`:180-189`），其底層 `FoodItemRepository.get_by_id`（`food_item_repo.py:20-28`）只回傳 `deleted_at IS NULL` 的列；而 `food_item_service.py:206-226` 有將 FoodItem 軟刪除的路徑。此時 PATCH `serving_count` 的行為未經測試驗證（見待確認）。
- `app/api/v1/endpoints/nutrition/food_item.py`、`diet_log.py`：`POST /food-items/`、`POST /diet-logs/` 沒有 rate limit 依賴，只有 `POST /diet-logs/batch` 有；known-design §24 只記錄 batch 與 workout 的 rate limit。

## 待確認
- 路由完整前綴：`nutrition_router` 由 `register_routes` 掛到 `api_router`，本文件寫作 `/v1/...` 是依 note 文件慣例與 `settings.API_V1_STR` 推得，未逐層讀 `app/api/v1/api.py` 確認。
- `DietLogService.update_log` 在食物已被軟刪除（`get_by_id` 過濾 `deleted_at`）時會得到 `NotFoundError`，未讀測試確認這是否為預期行為；硬刪除時 `food_item_id` 為 NULL 走 ratio 縮放分支（欄位註解已說明）。
- `food_item_service.py:206-226` 的「硬刪除遇 `IntegrityError`」實際可能由哪些外鍵觸發，未讀 migration 與其他引用模型確認（`DietLog.food_item_id` 為 `SET NULL`，`parent_id` 為 `RESTRICT`）。
- `FoodItemService.update_food` 對 Fork（非公開）由建立者編輯，且 `is_public` 為 False 時略過重複檢查，僅依程式碼推得；未讀對應整合測試。
- `app/api/v1/docs/nutrition/*.py` 與 `app/api/v1/docs/admin/food_item.py` 的 OpenAPI 文案、以及各端點的錯誤回應清單未讀。
- `GET /v1/food-items/{food_id}` 單筆讀取（`_get_authorized_food`）只擋「非公開且非建立者」，其他人的 Public 根項目與他人的 Fork 之間的可見性差異，僅依程式碼陳述，未讀測試確認。
- `insights` 中 verdict、weight 推估與 LOCF 邏輯（health／user 側）未讀完，本文件未涵蓋。
- 未讀 `tests/` 內任何 nutrition 測試檔的內容（僅確認存在）；圖中行為皆來自程式碼。
- `app/core/config.py` 中測試模式下 `diet_log_batch_*` 設為 10000（僅在 grep 結果看到），生效條件未讀。
