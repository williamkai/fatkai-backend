# life_calculator 功能流程
來源檔案：
- `CONTEXT.md`（Life Calculator 段落：Tracked Person、Life Goal）、`AGENTS.md`、`docs/decisions/known-design-decisions.md`（§32、R-080）
- `app/api/v1/endpoints/life_calculator/__init__.py`、`app/api/v1/endpoints/life_calculator/people.py`、`app/api/v1/endpoints/life_calculator/goals.py`
- `app/api/v1/api.py`（僅讀路由掛載）、`app/api/v1/docs/life_calculator/people.py`、`app/api/v1/docs/life_calculator/goals.py`（僅讀 responses）
- `app/features/life_calculator/constants.py`
- `app/features/life_calculator/models/life_calculator_person.py`、`app/features/life_calculator/models/life_goal.py`
- `app/features/life_calculator/repositories/life_calculator_person_repo.py`、`app/features/life_calculator/repositories/life_goal_repo.py`
- `app/features/life_calculator/services/life_calculator_person_service.py`、`app/features/life_calculator/services/life_goal_service.py`
- `app/features/life_calculator/schemas/life_calculator_person_schema.py`、`app/features/life_calculator/schemas/life_goal_schema.py`、`app/features/life_calculator/schemas/_validators.py`
- `app/shared/base_repository.py`（`create`、`update_instance`、`soft_delete`、`_list_changed_since`、`_paginate`）、`app/database/postgres.py`（`save_to_db`）、`app/database/base.py`（`SoftDeleteMixin`、`SyncUUIDMixin`）
- `app/shared/types.py`（`ClientUuid`、`SyncAfterId`、`validate_sync_cursor`）、`app/shared/constants.py`（`LifeGoalStatus`、`Gender`、`ModuleCode`）
- `app/api/dependencies/providers/services.py`、`app/api/dependencies/providers/repos.py`、`app/api/dependencies/guards/auth.py`（僅讀 `CurrentUser` 定義）

## 概觀
- life_calculator 提供「追蹤對象」（LifeCalculatorPerson，自己與家人）與「人生目標」（LifeGoal，可綁定一位追蹤對象）的 CRUD 與 PWA 增量同步。
- 後端不做年齡、剩餘天數或剩餘週數計算；Read DTO 只是把 ORM 欄位原樣輸出（`birthday`、`expected_age` 等），計算由前端負責（依 `expected_age` 為 NULL 時前端改用性別平均餘命預設值，見 model 欄位 comment）。
- 只有 PostgreSQL；未讀到 Redis、外部服務、Use Case、`FileService`、`BackgroundTasks` 被本 feature 使用。
- 兩個 Service 各自注入「同 feature」的兩個 Repository，沒有跨 feature 依賴；所有讀寫皆以 `user_id` owner-scope。
- 全部 endpoint 注入 `CurrentUser`；路由掛在 `/life-calculator/people` 與 `/life-calculator/goals`，router 未掛 `require_module`。
- 寫入路徑皆為「Service 公開方法 commit 一次」；建立採 `client_uuid` 冪等鍵。

## 1. 建立追蹤對象（Person）
`POST /v1/life-calculator/people/`（`CurrentUser`）。先以 `client_uuid` 冪等檢查，再檢查每人上限 20 位，最後在 SAVEPOINT 內建立並處理併發 IntegrityError。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant PS as PersonService
    participant PR as PersonRepo
    participant DB as PostgreSQL

    C->>EP: POST people body
    Note over EP: Pydantic 驗證<br/>birthday 不可晚於 today_tpe<br/>expected_age 1 到 150
    EP->>PS: create_person user_id obj_in
    PS->>PS: _create_person_uncommitted
    PS->>PR: get_by_user_and_client_uuid 含已刪除列
    PR->>DB: SELECT user_id 與 client_uuid
    alt 已存在
        PR-->>PS: 既有列
        PS->>DB: commit
        PS-->>EP: LifeCalculatorPersonRead
    else 不存在
        PS->>PR: count_by_user 未刪除筆數
        alt 筆數大於等於 20
            PS-->>EP: BusinessError
        else 未達上限
            PS->>PR: create data 加 user_id 於 begin_nested
            PR->>DB: INSERT 並 flush 再 refresh
            opt IntegrityError 被包成 DatabaseError
                PS->>PR: 重查 client_uuid
                Note over PS: 查到則回傳 race 勝出者<br/>查不到則重新拋出 DatabaseError
            end
            PS->>DB: commit 唯一一次
            PS-->>EP: LifeCalculatorPersonRead
        end
    end
    EP-->>C: ResponseSchema LifeCalculatorPersonRead
```

- commit 由 `LifeCalculatorPersonService.create_person` 負責；Repository 只 flush。冪等命中時也會走到 `commit()`（此時沒有新寫入）。
- 冪等：`client_uuid` 在 model 為全表唯一（`SyncUUIDMixin`）；Web 端不帶時 schema 以 `uuid4` 自動產生。`get_by_user_and_client_uuid` 刻意含已軟刪除列，重送已刪除資源的建立請求會回傳該 tombstone（Repository docstring 標 L-B20-01）。
- 上限：`LIFE_CALCULATOR_PEOPLE_MAX_PER_USER = 20`，檢查在冪等檢查之後；沒有鎖，兩個併發請求可能超出 1 筆（`constants.py` docstring 引用 known-design §32 為可接受邊界）。
- 錯誤：超過上限拋 `BusinessError`；DB 錯誤由 `save_to_db` 包成 `DatabaseError`（`from e`），Service 僅在 `__cause__` 為 `IntegrityError` 且重查得到列時吞掉並回傳既有列，否則 `raise`。
- Redis：不使用。權限：`CurrentUser`（Cookie access token），不套用模組守衛。

## 2. 更新／刪除追蹤對象（Person）
`PATCH /v1/life-calculator/people/{person_id}`、`DELETE /v1/life-calculator/people/{person_id}`。兩者都先以 owner-scope 查詢取得資源；刪除為軟刪除並顯式解除目標綁定。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant PS as PersonService
    participant PR as PersonRepo
    participant GR as GoalRepo
    participant DB as PostgreSQL

    C->>EP: PATCH 或 DELETE people person_id
    EP->>PS: update_person 或 delete_person<br/>person_id current_user obj_in
    PS->>PR: get_owned_by_id person_id user_id
    PR->>DB: SELECT id 與 user_id 且 deleted_at IS NULL
    alt 查無 含他人資源與已刪除
        PS-->>EP: NotFoundError 找不到該追蹤對象
    else PATCH
        PS->>PS: obj_in.model_dump exclude_unset
        PS->>PR: update_instance person update_data
        PR->>DB: setattr 後 flush 再 refresh
        PS->>DB: commit 唯一一次
        PS-->>EP: LifeCalculatorPersonRead
    else DELETE
        PS->>PR: soft_delete person_id
        PR->>DB: UPDATE deleted_at 與 updated_at 為 now_utc
        alt rowcount 為 0
            PS-->>EP: NotFoundError
        else 成功
            PS->>GR: unbind_person person_id
            GR->>DB: UPDATE life_goals SET person_id NULL 與 updated_at
            PS->>DB: commit 唯一一次
            PS-->>EP: True
        end
    end
    EP-->>C: ResponseSchema
```

- commit 由 `LifeCalculatorPersonService` 負責；`soft_delete`、`unbind_person`、`update_instance` 都只 flush。
- IDOR：`LifeCalculatorPersonRepository.get_owned_by_id` 同時以 `id` 與 `user_id` 過濾並排除已刪除，他人資源與不存在一律 `NotFoundError`（Repository docstring 標 L-058）。
- PATCH 欄位規則（`LifeCalculatorPersonUpdate`）：`relation_label`、`birthday` 可省略但不可明確傳 null（`reject_explicit_null_fields`）；`gender`、`expected_age` 明確傳 null 會被寫入 NULL（`exclude_unset` 保留）；`birthday` 不可晚於 `today_tpe()`（`reject_future_birthday`，日期一律走 `app/utils/date_utils.py`）。
- 刪除時 `soft_delete` 同時更新 `updated_at`，讓 PWA 增量同步能追到刪除；因軟刪除是 UPDATE，DB 的 `ON DELETE SET NULL` 不觸發，所以 Service 顯式呼叫 `unbind_person`（該處註解說明）。`unbind_person` 同樣更新目標的 `updated_at`，使同步能看到 `person_id` 變為 null。
- 沒有 `FOR UPDATE` 行鎖；Redis 不使用。權限：`CurrentUser`。

## 3. 建立人生目標（LifeGoal）
`POST /v1/life-calculator/goals/`（`CurrentUser`）。schema 先正規化量化欄位；Service 做冪等檢查、綁定對象的所有權檢查，再於 SAVEPOINT 內建立。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant GS as GoalService
    participant GR as GoalRepo
    participant PR as PersonRepo
    participant DB as PostgreSQL

    C->>EP: POST goals body
    Note over EP: LifeGoalCreate 驗證<br/>target_quantity 空則清空其餘量化欄位<br/>有值則 current 預設 0 step 預設 1
    EP->>GS: create_goal user_id obj_in
    GS->>GS: _create_goal_uncommitted
    GS->>GR: get_by_user_and_client_uuid 含已刪除列
    alt 已存在
        GR-->>GS: 既有列
    else 不存在
        opt person_id 不為 None
            GS->>GS: _assert_person_owned
            GS->>PR: get_owned_by_id person_id user_id
            alt 查無
                GS-->>EP: BusinessError 指定的追蹤對象不存在或不屬於此使用者
            end
        end
        GS->>GR: create data 加 user_id 於 begin_nested
        GR->>DB: INSERT 並 flush 再 refresh
        opt IntegrityError 被包成 DatabaseError
            GS->>GR: 重查 client_uuid
            Note over GS: 查到則回傳既有列<br/>否則重新拋出
        end
    end
    GS->>DB: commit 唯一一次
    GS-->>EP: LifeGoalRead
    EP-->>C: ResponseSchema LifeGoalRead
```

- commit 由 `LifeGoalService.create_goal` 負責；`_create_goal_uncommitted` 只 flush，回傳 ORM 物件。
- 冪等與 race 處理與第 1 節相同；`get_by_user_and_client_uuid` 亦含已刪除列。
- 欄位規則（`LifeGoalCreate`）：`title` 1 到 200 字；`status` 預設 `LifeGoalStatus.NOT_STARTED`；`target_quantity`、`quantity_step` 需大於 0，`current_quantity` 需大於等於 0；`quantity_unit` 最長 20 字。
- `person_id` 為 NULL 代表自己的通用目標；FK 為 `ON DELETE SET NULL`（model）。
- 錯誤：綁定對象不屬於本人時拋 `BusinessError`（不是 `NotFoundError`）；Redis 不使用；權限 `CurrentUser`。

## 4. 更新／刪除人生目標與量化欄位不變量
`PATCH /v1/life-calculator/goals/{goal_id}`、`DELETE /v1/life-calculator/goals/{goal_id}`。PATCH 需以資料庫現值合併後檢查量化欄位不變量（`_apply_quantity_invariants`，docstring 標 M-011）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant GS as GoalService
    participant GR as GoalRepo
    participant PR as PersonRepo
    participant DB as PostgreSQL

    C->>EP: PATCH 或 DELETE goals goal_id
    Note over EP: PATCH 先經 LifeGoalUpdate<br/>title 與 status 不可明確 null<br/>target_quantity 明確 null 則清空其餘量化欄位
    EP->>GS: update_goal 或 delete_goal<br/>goal_id current_user obj_in
    GS->>GR: get_owned_by_id goal_id user_id
    GR->>DB: SELECT id 與 user_id 且 deleted_at IS NULL
    alt 查無
        GS-->>EP: NotFoundError 找不到該目標
    else PATCH
        GS->>GS: obj_in.model_dump exclude_unset
        opt person_id 在 update_data 且不為 None
            GS->>PR: get_owned_by_id person_id user_id
            Note over GS: 查無則 BusinessError
        end
        GS->>GS: _apply_quantity_invariants goal update_data
        GS->>GR: update_instance goal update_data
        GR->>DB: setattr 後 flush 再 refresh
        GS->>DB: commit 唯一一次
        GS-->>EP: LifeGoalRead
    else DELETE
        GS->>GR: soft_delete goal_id
        GR->>DB: UPDATE deleted_at 與 updated_at
        alt rowcount 為 0
            GS-->>EP: NotFoundError
        else 成功
            GS->>DB: commit 唯一一次
            GS-->>EP: True
        end
    end
    EP-->>C: ResponseSchema
```

`_apply_quantity_invariants` 決策（僅在 update_data 含 `target_quantity`、`current_quantity`、`quantity_unit`、`quantity_step` 任一欄位時執行）：

```mermaid
flowchart TD
    A[update_data 含量化欄位?] -->|否| Z[直接結束]
    A -->|是| B[target = update_data 的 target_quantity 或 goal 現值]
    B --> C{target 為 None?}
    C -->|是| D{current 或 unit 或 step<br/>在 update_data 為非 None?}
    D -->|是| E[BusinessError 未設定目標總量時不可設定其餘量化欄位]
    D -->|否| Z
    C -->|否| F{goal 現值 target 為 None?<br/>即首次量化}
    F -->|是| G[current 為 None 則補 0<br/>step 為 None 則補 1]
    F -->|否| H
    G --> H{current 或 step 明確為 None?}
    H -->|是| I[BusinessError 已設定目標總量時累積量與步進值不可清空]
    H -->|否| Z
```

- commit 由 `LifeGoalService` 負責；Repository 只 flush。
- `status` 是自由欄位：程式碼中未讀到狀態轉移限制（`not_started`／`in_progress`／`done` 可任意互轉），因此不畫 `stateDiagram-v2`。
- IDOR：`LifeGoalRepository.get_owned_by_id` 以 `id` 與 `user_id` 過濾並排除已刪除，他人資源回 `NotFoundError`；PATCH 換綁 `person_id` 時另驗證新對象屬於本人。`person_id` 明確傳 null 會解除綁定（不觸發所有權檢查）。
- 刪除目標不影響追蹤對象；Redis 不使用；無行鎖。權限 `CurrentUser`。

## 5. 查詢、同步與 DTO 組裝
`GET /v1/life-calculator/people/`（不分頁）、`GET /v1/life-calculator/people/sync`、`GET /v1/life-calculator/goals/`（搜尋，分頁）、`GET /v1/life-calculator/goals/sync`。皆為唯讀，不 commit。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant S as Service
    participant R as Repository
    participant DB as PostgreSQL

    C->>EP: GET people 或 people sync 或 goals 或 goals sync
    Note over EP: Query 參數轉成 SearchParams 或 SyncParams<br/>sync 的 after_id 必須搭配 since
    EP->>S: list_people 或 sync_people 或 search_goals 或 sync_goals
    alt list_people
        S->>R: list_by_user 依 created_at 升冪 排除已刪除
    else search_goals
        S->>R: search_goals user_id person_id status page per_page
        R->>DB: WHERE user_id 可選 person_id 與 status 依 created_at 降冪 排除已刪除
    else sync
        S->>R: list_changed_since user_id since after_id page per_page
        R->>DB: WHERE user_id 與 updated_at 大於 since 含已刪除
        Note over R: 帶 after_id 時改用 updated_at 與 id 的 keyset 條件並忽略 page
    end
    R-->>S: ORM 列 或 PaginationResult
    S->>S: model_validate 轉成 Read 或 SyncRead
    S-->>EP: list 或 PageData
    EP-->>C: ResponseSchema 或 PageResponseSchema
```

- Service 只做 `model_validate`：`LifeCalculatorPersonRead`（`id`、`client_uuid`、`relation_label`、`birthday`、`gender`、`expected_age`、`updated_at`）、`LifeGoalRead`（含量化欄位與 `person_id`）；`*SyncRead` 多一個 `deleted_at`，裝置據此從本地鏡像移除。此路徑沒有年齡、剩餘時間計算，也沒有呼叫日期 helper。
- 分頁：`LifeGoalSearchParams` 預設 `per_page=20`、上限 100；sync 預設 100、上限 200；`list_people` 不分頁，其有界前提由建立端上限 20 位保證（`constants.py`）。
- `sync`：`since` 為 None 代表回傳全部歷史（含已刪除）；`_list_changed_since` 刻意不呼叫 `_filter_not_deleted`。以 `updated_at` 為游標，故 `soft_delete` 與 `unbind_person` 都會同步更新 `updated_at`。
- 所有查詢都以 `user_id` owner-scope；loader 只有 `noload` 關聯（`_read_opts`），符合 `lazy="raise"` 規則。
- 無 commit、無 Redis；權限 `CurrentUser`。

## 觀察（非圖）
- `app/api/v1/endpoints/life_calculator/people.py` 與 `goals.py` 所有 handler 只注入 `CurrentUser`，router（`app/api/v1/endpoints/life_calculator/__init__.py:5-6`）未掛 `require_module`；`ModuleCode`（`app/shared/constants.py:75-88`）也沒有 life calculator 對應代碼。
- AGENTS.md 的 IDOR 規則寫「否則拋 `AccessDeniedError`」；本 feature 以 owner-scope 查詢後回 `NotFoundError`（`life_calculator_person_service.py:62-64`、`life_goal_service.py:63-65`），Repository 註解說明是為避免以 ID 探測（`life_calculator_person_repo.py:18`、`life_goal_repo.py:19`）。
- 建立／更新目標時，綁定他人或不存在的 `person_id` 拋 `BusinessError`（`life_goal_service.py:93`、`life_goal_service.py:134`），與上一項的 `NotFoundError` 錯誤類型不同。
- `_create_person_uncommitted` 先做 `client_uuid` 冪等回傳、再做上限檢查（`life_calculator_person_service.py:83-92`）；冪等命中已刪除列時直接回傳 tombstone（`life_calculator_person_repo.py:43-58`）。
- 人數上限檢查與建立之間沒有鎖（`app/features/life_calculator/constants.py`，docstring 已引用 known-design §32 為可接受邊界）；known-design R-080 另記錄「person list 載入全部有效對象、goal search／sync 每頁先 count」為刻意取捨。
- `LifeCalculatorPersonUpdate.gender`、`expected_age` 與 `LifeGoalUpdate` 多數欄位允許明確傳 null 來清除（`life_calculator_person_schema.py:60-61`、`life_goal_schema.py:75-85`）；目標的 `person_id` 傳 null 會解除綁定。
- `LifeGoalUpdate.normalize_quantity_fields` 只處理「明確清除 target」的方向，其餘由 Service 的 `_apply_quantity_invariants` 補足（`life_goal_schema.py:92-98`、`life_goal_service.py:108-129`）。
- `get_latest_updated_at` 兩個 Repository 皆有定義（`life_calculator_person_repo.py:77`、`life_goal_repo.py:79`），在 `app` 內 grep 不到 life_calculator 的呼叫端（finance 有自己的同名方法）。

## 待確認
- `create_person`、`create_goal` 冪等命中既有列時仍執行 `commit()`，此行為未在文件中的 Service 註解說明，僅依程式流程推得。
- 未讀到：`current_quantity` 是否不得大於 `target_quantity` 的檢查（schema 與 Service 皆未見）；也未讀取前端，因此「年齡、剩餘天數／週數」的實際計算位置只依 model comment 與 CONTEXT 推斷。
- `get_latest_updated_at` 的實際呼叫端（例如同步檢查點）未在 `app` 內找到，是否被其他 feature 或測試使用未確認。
- 未讀 `tests/integration/api/test_life_calculator_api_integration.py` 內容，圖中行為未與測試比對；`get_db()` 例外時的 rollback 細節與 `CurrentUser` 內部的 token／epoch 驗證（`get_current_user`）屬 auth feature，未在本文展開。
