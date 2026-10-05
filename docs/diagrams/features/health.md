# health 功能流程
來源檔案：
- `CONTEXT.md`、`AGENTS.md`、`docs/decisions/known-design-decisions.md`（第 11、12、37 節及 PWA 同步相關段落）
- `app/api/v1/endpoints/health/__init__.py`、`app/api/v1/endpoints/health/body_metric.py`
- `app/api/v1/endpoints/insights.py`、`app/api/v1/endpoints/nutrition/diet_log.py`（僅讀 `/dashboard` 路由與 router-level 依賴）
- `app/features/health/constants.py`、`app/features/health/types.py`
- `app/features/health/models/body_metric_log.py`
- `app/features/health/repositories/body_metric_log_repo.py`
- `app/features/health/services/body_metric_service.py`
- `app/features/health/schemas/body_metric_schema.py`、`app/features/health/schemas/_decimal_types.py`
- `app/features/health/utils/__init__.py`、`app/features/health/utils/metric_targets.py`、`app/features/health/utils/numeric.py`
- `app/use_cases/health/body_metric_use_case.py`、`app/use_cases/health/get_weight_trend.py`、`app/use_cases/health/schemas.py`
- `app/features/health/utils/weight_trend.py`（體重趨勢純計算）
- `app/use_cases/dashboard/get_daily_dashboard.py`
- `app/use_cases/insights/get_energy_balance_insights.py`（`_load_daily_series`、`_build_locf_series` 等 health 相關段落）
- `app/use_cases/sync/get_sync_status_use_case.py`
- `app/shared/base_repository.py`（`create`、`update`、`soft_delete`、`_list_changed_since`、`_latest_changed_at`、`_paginate`）
- `app/database/postgres.py`（`save_to_db`、`safe_constraint_name`）、`app/database/base.py`（`TimestampMixin`、`SyncUUIDMixin`）
- `app/api/dependencies/guards/permissions.py`（`require_module`）、`app/features/*/services/module_availability_service.py`（`ensure_available`）
- `app/api/dependencies/providers/repos.py`、`services.py`、`use_cases.py`

## 概觀
- health feature 目前只有一個實體 `BodyMetricLog`（Body Metric，屬 `health` Module；`ModuleCode.BODY_METRIC`），路由掛在 `/v1/body-metrics`。
- 每位 User 每個 `record_date` 只有一筆未刪除紀錄（partial unique index `uq_body_metric_user_date`）；BMR、TDEE、目標熱量、`goal_type`、`calorie_offset` 都是寫入當下的快照。
- 寫入（POST、PATCH）走 `BodyMetricUseCase`，因為需要讀 User profile；DELETE 與所有讀取直接走 `BodyMetricService`。
- 本流程只讀取 UserProfile，未讀到任何 health 寫入回 profile 的程式碼（目標體重 `target_weight_kg` 只在 insights 讀取）。
- 外部服務：PostgreSQL；Redis 僅用於 `require_module` 的模組全域停用檢查。本流程未讀到 Resend、Turnstile 被 health 使用。
- 也支援 PWA 離線同步：`client_uuid` 冪等建立、`GET /sync` 增量拉取、tombstone（軟刪除）。
- `GET /trend` 提供體重平滑趨勢分析（見第 9 節）；PWA 本機優先模式在前端重算同一組規則，後端為權威（known-design 第 77 節）。

## 1. 建立身體指標（POST /v1/body-metrics/）
`POST /v1/body-metrics/`，router 掛 `require_module(ModuleCode.BODY_METRIC)`，注入 `CurrentUser`。`BodyMetricUseCase.create_log` 先讀 profile，再呼叫 `BodyMetricService._create_log_uncommitted`，最後由 Use Case commit 一次。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as BodyMetricUseCase
    participant UR as UserRepository
    participant BS as BodyMetricService
    participant BR as BodyMetricLogRepository
    participant DB as PostgreSQL

    C->>EP: POST body-metrics
    EP->>UC: create_log user_id obj_in
    UC->>UR: get_with_profile_by_id
    UR-->>UC: User 含 profile
    UC->>UC: _to_health_profile_context
    UC->>BS: _create_log_uncommitted
    BS->>BR: get_by_user_and_client_uuid 含已刪除列
    alt 已存在同 client_uuid
        BR-->>BS: 既有紀錄
        BS-->>UC: 直接回傳既有紀錄
    else 不存在
        BS->>BS: target_date 為 record_date 或 today_tpe
        BS->>BR: get_by_date
        opt 該日已有未刪除紀錄
            BS-->>UC: 拋 ConflictError 該日期已存在
        end
        BS->>BS: _process_metric_data 見第 2 節
        BS->>DB: begin_nested SAVEPOINT 並 create flush
        alt IntegrityError 被包成 DatabaseError
            BS->>BR: get_by_user_and_client_uuid 回查
            alt 回查有資料
                BS-->>UC: 回傳搶先建立的紀錄
            else 回查落空
                BS-->>UC: 拋 ConflictError 依 constraint 名稱選訊息
            end
        end
    end
    UC->>DB: session.commit 唯一一次
    UC-->>EP: BodyMetricRead.model_validate
    EP-->>C: ResponseSchema BodyMetricRead
```

- commit 由 `BodyMetricUseCase` 負責；`BodyMetricService._create_log_uncommitted` 與 Repository 只 flush。`BodyMetricService.create_log`（自行 commit）在 endpoint 路徑上未被呼叫。
- 冪等：以 `(user_id, client_uuid)` 先查（刻意包含已刪除列，回傳 tombstone，見 `get_by_user_and_client_uuid` docstring）；併發時靠 `client_uuid` 全表唯一索引 `ix_body_metric_logs_client_uuid` 與 SAVEPOINT，`IntegrityError` 後再回查。`client_uuid` 未帶時由 schema `default_factory=uuid4` 產生。
- 鎖：建立路徑沒有 `FOR UPDATE`，靠唯一索引處理併發。
- 錯誤處理：同日重複 `ConflictError`；回查落空時若 `safe_constraint_name` 等於 `ix_body_metric_logs_client_uuid` 回「用戶端識別碼衝突」，否則回「該日期已存在」；其他 `DatabaseError` 原樣 raise。`birthday` 之後的測量日拋 `BusinessError`。
- 權限：`require_module`（admin 免檢；非 admin 需 `active_modules` 含 `body_metric`，再查 Redis 全域停用集合，Redis 失敗 fail-closed 回 503）。
- 輸入驗證（`BodyMetricCreate`）：`weight` 必填且 `gt=0`；體重、身高、體脂皆以 `BodyMetricApiDecimal` 限 6 位數、2 位小數、最大 `9999.99`；`body_fat` 0～100。

## 2. BMR / TDEE 與快照計算（建立與更新共用）
`_process_metric_data` 在寫入前正規化、繼承缺漏欄位、快照 profile 並計算 BMR、TDEE、`target_calories`。

```mermaid
flowchart TD
    A[_process_metric_data] --> B[_normalize_metric_fields<br/>weight height body_fat 取 2 位小數]
    B --> C{profile.birthday 存在<br/>且 target_date 早於生日}
    C -- 是 --> X[拋 BusinessError 測量日期不可早於生日]
    C -- 否 --> D[_inherit_missing_fields]
    D --> D1{height 或 activity_level 缺}
    D1 -- 是 --> D2[get_latest_log before_date 為 target_date<br/>繼承最新紀錄的 height 與 activity_level]
    D1 -- 否 --> E
    D2 --> E[設定 goal_type 與 calorie_offset<br/>建立時取自 profile 更新時沿用該筆快照]
    E --> F[_compute_metabolic_snapshot]
    F --> G{gender birthday height<br/>activity_level weight 齊全}
    G -- 否 --> H[bmr tdee target_calories 設為 None]
    G -- 是 --> I[_calculate_age 以 target_date 為基準]
    I --> J[_calculate_tdee Mifflin-St Jeor<br/>gender 非 M 一律用女性公式]
    J --> K[decimal_round 2 位 並檢查 METABOLIC_MAX]
    K --> L[target_calories 為 max tdee 加 offset 與 bmr<br/>取整數 並檢查 TARGET_CALORIES_MAX]
    L --> M{超出可儲存範圍}
    M -- 是 --> Y[拋 BusinessError 計算結果超出可儲存範圍]
    M -- 否 --> N[寫入 bmr tdee target_calories]
```

- 數值路徑一律 `decimal_round(to_decimal(value), places)`；`BODY_METRIC_PLACES = 2`，`target_calories` 為 0 位。
- 活動量倍率取自 `ACTIVITY_MULTIPLIERS`；`ActivityLevel(activity_level)` 轉換失敗（`ValueError`）時退回 `SEDENTARY`。
- 年齡以 `record_date` 為基準（非今天），符合 known-design 第 11 節的歷史快照語意。
- `_compute_metabolic_snapshot` 用 `profile.gender`（`Gender` enum）；`BodyMetricUseCase._to_health_profile_context` 在 profile 為 `None` 時使用 `goal_type=MAINTAIN`、`calorie_offset=0`、`gender=None`、`birthday=None`（此時 bmr/tdee/target_calories 皆為 `None`）。

## 3. 更新身體指標（PATCH /v1/body-metrics/{log_id}）
`PATCH /v1/body-metrics/{log_id}`。`BodyMetricUseCase.update_log` 以目前登入者的 profile 建立 `BodyMetricProfileContext`，交給 `BodyMetricService._update_log_uncommitted`，由 Use Case commit。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as BodyMetricUseCase
    participant UR as UserRepository
    participant BS as BodyMetricService
    participant BR as BodyMetricLogRepository
    participant DB as PostgreSQL

    C->>EP: PATCH body-metrics id
    EP->>UC: update_log log_id current_user obj_in
    UC->>UR: get_with_profile_by_id
    UC->>BS: _update_log_uncommitted
    BS->>BR: get_by_user_and_id_for_update
    BR->>DB: SELECT FOR UPDATE 限 owner 且未刪除
    alt 查無列
        BS->>BR: get_by_id 不限 owner
        alt 該 id 存在
            BS-->>UC: 拋 AccessDeniedError 無權修改
        else 不存在
            BS-->>UC: 拋 NotFoundError
        end
    end
    alt update_data 與現值完全相同
        BS-->>UC: 直接回傳原列 不寫入
    else 有差異
        BS->>BS: _merge_metric_updates 見下方說明
        BS->>BR: update log_id update_data
        BR->>DB: UPDATE 並 flush 後重新 get_by_id
    end
    UC->>DB: session.commit 唯一一次
    UC-->>EP: BodyMetricRead
    EP-->>C: ResponseSchema BodyMetricRead
```

`_merge_metric_updates` 規則（依程式碼）：
- 只更新 `body_fat` 時（未帶 weight、height、activity_level）不重算衍生欄位，直接提早 return。
- 有帶 `weight`、`height` 或 `activity_level` 時，以請求值或原列值合併，再呼叫 `_process_metric_data`，並傳入 `plan_goal_type=log.goal_type`、`plan_calorie_offset=log.calorie_offset`，沿用原快照，不採用 profile 目前值。
- `height` 或 `activity_level` 明確送 `null` 代表清除：合併後把該欄位設為 `None`，並把 `bmr`、`tdee`、`target_calories` 設為 `None`。
- `weight` 明確 `null` 由 `BodyMetricUpdate.reject_required_field_nulls` 拒絕；`record_date` 不在 `BodyMetricUpdate` 內，無法變更（known-design 第 12 節）。

- commit 由 `BodyMetricUseCase` 負責；Repository 只 flush。
- 鎖：`get_by_user_and_id_for_update` 以 `with_for_update(of=self.model)` 鎖定該列，讓合併使用最新狀態。
- 錯誤處理：`AccessDeniedError`、`NotFoundError`、`BusinessError`（同第 2 節）；Repository 的 flush 失敗會被 `save_to_db` 包成 `DatabaseError`。
- 權限：`require_module` 加上 owner 條件；known-design 第 11 節明訂 admin 不可代改。

## 4. 刪除（DELETE /v1/body-metrics/{log_id}）
`DELETE /v1/body-metrics/{log_id}`，直接走 `BodyMetricService.delete_log`，不經 Use Case（不需 profile）。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant BS as BodyMetricService
    participant BR as BodyMetricLogRepository
    participant DB as PostgreSQL

    C->>EP: DELETE body-metrics id
    EP->>BS: delete_log log_id current_user
    BS->>BR: get_by_id 未刪除
    alt 不存在
        BS-->>EP: 拋 NotFoundError
    else user_id 不等於 current_user.user_id
        BS-->>EP: 拋 AccessDeniedError 無權刪除
    else 通過
        BS->>BR: soft_delete log_id
        BR->>DB: UPDATE deleted_at 與 updated_at 皆為 now_utc
        alt rowcount 為 0
            BS-->>EP: 拋 NotFoundError
        end
        BS->>DB: session.commit 唯一一次
        BS-->>EP: True
    end
    EP-->>C: ResponseSchema bool
```

- commit 由 `BodyMetricService` 負責。
- 軟刪除同時明確更新 `updated_at`，讓 `/sync` 能把 tombstone 帶給離線裝置（`soft_delete` docstring）。
- 之後同一天可再建立新紀錄（唯一索引有 `deleted_at IS NULL` 條件）。

## 5. 查詢：列表、最新、日期範圍（GET）
三個讀取端點都走 `BodyMetricService`，Service 不 commit。日期參數都是純 `date`，Repository 直接以 `record_date` 比較。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant BS as BodyMetricService
    participant BR as BodyMetricLogRepository
    participant DB as PostgreSQL

    C->>EP: GET body-metrics 帶 start_date end_date page per_page
    EP->>BS: search_logs
    BS->>BR: search_logs
    BR->>DB: WHERE user_id 且 record_date 區間 且未刪除<br/>ORDER BY record_date DESC 分頁
    BR-->>BS: PaginationResult
    BS-->>EP: PageData BodyMetricRead
    C->>EP: GET body-metrics latest 帶 as_of_date
    EP->>BS: get_latest_log
    BS->>BS: cutoff_date 為 as_of_date 或 today_tpe
    BS->>BR: get_latest_log before_date
    BR->>DB: record_date 小於等於 cutoff 取最新 1 筆
    alt 無紀錄
        BS-->>EP: 拋 NotFoundError 找不到任何身體數據紀錄
    end
    BS-->>EP: BodyMetricRead
```

- 列表：`BodyMetricSearchParams` 預設 `page=1`、`per_page=20`，上限 100；`start_date`／`end_date` 皆含端點（`>=`、`<=`），順序由 `validate_date_range_order` 驗證；依 `record_date` 倒序。
- 最新：`as_of_date` 未帶時使用 `today_tpe()`（Taipei 日曆日）；以 `record_date <= cutoff` 取最新一筆。
- 所有查詢皆以 `user_id` 限定 owner；讀取用 `noload(BodyMetricLog.user)`，符合 `lazy="raise"`。
- 權限：同樣由 router-level `require_module(ModuleCode.BODY_METRIC)`。

## 6. PWA 增量同步（GET /v1/body-metrics/sync）與同步檢查點
`GET /v1/body-metrics/sync` 依 `updated_at` 游標回傳異動紀錄（含已刪除），供 PWA 本地鏡像追上伺服器。另有 `GetSyncStatusUseCase` 彙總各模組最新 `updated_at`，health 側提供 `BodyMetricLogRepository.get_latest_updated_at`。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant BS as BodyMetricService
    participant BR as BodyMetricLogRepository
    participant DB as PostgreSQL

    C->>EP: GET body-metrics sync 帶 since after_id page per_page
    Note over EP: BodyMetricSyncParams.validate_cursor<br/>呼叫 validate_sync_cursor 檢查 since 與 after_id
    EP->>BS: sync_logs
    BS->>BR: list_changed_since
    BR->>DB: 不過濾 deleted_at<br/>依 updated_at 與 id 遞增排序
    alt 同時帶 since 與 after_id
        Note over BR,DB: keyset 條件 updated_at id 大於游標 並忽略 page
    else 只帶 since
        Note over BR,DB: updated_at 大於 since 並使用 offset 分頁
    else 皆未帶
        Note over BR,DB: 回傳全部歷史含已刪除
    end
    BR-->>BS: PaginationResult
    BS-->>EP: PageData BodyMetricSyncRead 含 deleted_at
    EP-->>C: PageResponseSchema
```

- `per_page` 預設 100、上限 200；`BodyMetricSyncRead` 比 `BodyMetricRead` 多 `deleted_at`。
- 只讀不寫，不 commit；沒有 Redis 使用（模組停用檢查除外）。
- `GetSyncStatusUseCase.execute(user_id, active_modules)` 只對 `active_modules` 含 `body_metric` 者呼叫 `body_metric_repo.get_latest_updated_at`（`_latest_changed_at`，`max(updated_at)`，含軟刪除列），回傳 `SyncStatusItem`。該 Use Case 只讀。

## 7. 資料進入 dashboard（僅 health 側）
`GET /v1/diet-logs/dashboard`（另掛 `require_module(ModuleCode.BODY_METRIC)`）由 `GetDailyDashboardUseCase` 讀取 health 的最新快照，用於營養目標對比。

```mermaid
sequenceDiagram
    participant EP as DietLogEndpoint
    participant DU as GetDailyDashboardUseCase
    participant BR as BodyMetricLogRepository
    participant UR as UserRepository
    participant DB as PostgreSQL

    EP->>DU: execute user_id target_date
    DU->>BR: get_latest_log before_date 為 target_date
    BR->>DB: record_date 小於等於 target_date 取最新 1 筆
    DU->>UR: get_with_profile_by_id 讀 macro ratio
    DU->>DU: calorie_target_from_snapshot<br/>優先 target_calories 否則 tdee
    alt 無 latest_metric 或兩者皆 None
        DU-->>EP: nutrition_target_comparison 為 None
    else 有目標熱量
        DU-->>EP: 帶入 nutrition_target_comparison
    end
```

- health 側只提供 `BodyMetricLogRepository.get_latest_log` 與 `app.features.health.utils.calorie_target_from_snapshot`（用 `is not None` 判斷，`Decimal(0)` 視為有效值）。
- 全程只讀，不 commit；兩個查詢依序執行（同一 `AsyncSession`），與 known-design 第 36 節一致。
- 無 latest_metric 時不會拋錯，比較區塊為 `None`。

## 8. 資料進入 insights（僅 health 側）
`GET /v1/insights/energy-balance`（router 掛 `require_module(ModuleCode.DIET_LOG, ModuleCode.BODY_METRIC)`）由 `GetEnergyBalanceInsightsUseCase._load_daily_series` 讀 health 資料。

```mermaid
sequenceDiagram
    participant IU as GetEnergyBalanceInsightsUseCase
    participant BR as BodyMetricLogRepository
    participant DB as PostgreSQL

    IU->>BR: list_logs_in_range_asc start_date end_date
    BR->>DB: 區間內未刪除紀錄 record_date 遞增
    BR-->>IU: body_in_query
    IU->>BR: list_logs_up_to_asc end_date
    BR->>DB: end_date 以前全部未刪除紀錄 遞增
    BR-->>IU: body_for_locf
    IU->>IU: _resolve_effective_window 依 body_in_query
    IU->>IU: _build_locf_series 每日沿用 record_date 小於等於該日的最後一筆
    IU->>IU: calorie_target_from_snapshot 得到 target_kcal
```

- 兩個查詢依序 `await`（程式註解註明同一 `AsyncSession` 不可 gather）；`body_in_query` 供有效區間、實測體重與 weight 摘要，`body_for_locf` 只用於每日目標熱量（LOCF）。
- 純計算、不寫 DB、不 commit；Insights 也讀 `profile.target_weight_kg` 與 `goal_type`（User 側），health 未寫入這些欄位。
- 沒有體態紀錄時的 verdict code 為 `INSUFFICIENT_BODY_METRIC`（`app/use_cases/insights/schemas.py`）。

## 9. 體重趨勢分析（GET /v1/body-metrics/trend）
`GET /v1/body-metrics/trend`，router 掛 `require_module(ModuleCode.BODY_METRIC)`，注入 `CurrentUser` 與 `GetWeightTrendUseCaseDep`。`GetWeightTrendUseCase.execute` 協調 User（目標體重）與 BodyMetric（體重序列），純計算、不寫 DB、不 commit。

```mermaid
sequenceDiagram
    participant C as Client
    participant EP as Endpoint
    participant UC as GetWeightTrendUseCase
    participant UR as UserRepository
    participant BR as BodyMetricLogRepository
    participant WT as weight_trend utils
    participant DB as PostgreSQL

    C->>EP: GET body-metrics trend 帶 start_date end_date target_weight_kg 可選
    Note over EP: WeightTrendParams 驗證區間順序<br/>與 366 日曆天上限
    EP->>UC: execute user_id params
    alt 未帶 target_weight_kg
        UC->>UR: get_with_profile_by_id
        UR->>DB: 讀 User 與 profile
        UR-->>UC: profile.target_weight_kg 或 None
    end
    UC->>BR: list_logs_in_range_asc 起日往前 28 天 至 end_date
    BR->>DB: 區間內未刪除紀錄 record_date 遞增
    BR-->>UC: logs
    UC->>UC: 建成 record_date 對 weight 序列 每日最多一筆
    UC->>WT: build_ewma_trend 由區間第一筆起遞推
    UC->>WT: window_average flag_deviation 逐日填 daily
    UC->>WT: weekly_stats 週一起算 含與上週平均差
    UC->>WT: regression_loss_rate 14 與 28 日 classify_rate is_plateau
    UC->>WT: estimate_goal_eta 依 28 日速度 正負 20 百分比
    UC-->>EP: WeightTrendResponse daily weekly current goal
    EP-->>C: ResponseSchema
```

- 查詢起日往前多撈 `WEIGHT_TREND_LOOKBACK_DAYS`（28）天供視窗、回歸與停滯比較；回傳的 `daily` 只涵蓋 `start_date`～`end_date`，但 EWMA 與週統計用的是整段序列。
- 全程 `Decimal`，只在輸出時 `decimal_round`（ROUND_HALF_UP）到 2 位；`daily[].weight`、`weekly[].min/max` 為原值。
- 常數集中在 `app/features/health/constants.py` 的 `WEIGHT_TREND_*`、`WEIGHT_RATE_*`；純函式在 `app/features/health/utils/weight_trend.py`，不碰 DB。
- 無目標體重時 `goal` 為 `null`；有目標但無趨勢體重時 `goal.reason=no_trend_weight`，其餘原因見 `GoalEtaReason`。
- 與 `GET /insights/energy-balance` 的 `goal_progress` 不同：本處只依體重回歸，不含熱量資料。
- 前端 PWA 本機優先模式不呼叫此 API，由本地鏡像在 `weightTrendCompute.ts` 重算；後端改規則後以 `make weight-trend-golden out=PATH` 重產黃金資料給前端比對（known-design 第 77 節）。

## 10. 相依注入與守衛
- `BodyMetricRepoDep = get_repo(BodyMetricLogRepository)`（`providers/repos.py`）；`get_body_metric_service` 組 `BodyMetricService(session, body_metric_repo)`；`get_body_metric_use_case` 組 `BodyMetricUseCase(session, user_repo, body_metric_service)`；`get_weight_trend_use_case` 組 `GetWeightTrendUseCase(user_repo, body_metric_repo)`（唯讀，不需要 session）。
- `BodyMetricService` 只注入同 feature 的 repository；User 資料由 `BodyMetricUseCase` 提供 `BodyMetricProfileContext`（Health-owned dataclass），Service 不 import User 模型。
- 所有 endpoint 都注入 `CurrentUser`；router 級 `require_module(ModuleCode.BODY_METRIC)`，並無 public 路由。

## 觀察（非圖）
- `app/features/health/services/body_metric_service.py:219-227`、`264-273`：`create_log`、`update_log` 兩個 public 方法（自行 `commit`）在 endpoint 路徑上由 `BodyMetricUseCase` 改呼叫 `_..._uncommitted`（`app/use_cases/health/body_metric_use_case.py:146`、`153`）；未讀到其他呼叫者（未全域 grep 確認）。
- `app/features/health/services/body_metric_service.py:275-285`：`delete_log` 先以 `get_by_id`（僅 id 條件，`body_metric_log_repo.py:17-22`）讀取，再比對 `log.user_id`；AGENTS.md 允許「verify `resource.user_id == current_user.user_id`」的作法，此處為事實陳述。
- `app/features/health/services/body_metric_service.py:345-348`：PATCH 查無 owner 列時，再以 `get_by_id` 區分 `AccessDeniedError`（id 存在）與 `NotFoundError`。
- `app/features/health/services/body_metric_service.py:337-338`：`update_data` 為空時 `all(...)` 為真而直接回傳原列，Use Case 仍會 commit（`body_metric_use_case.py:159`）。
- `app/shared/base_repository.py:57-68`：`BaseRepository.update` 的 bulk `UPDATE` 未明確寫入 `updated_at`，而 `soft_delete` 的 docstring（`base_repository.py:93-97`）說明 onupdate 對 Core `update()` 不保證套用；`TimestampMixin.updated_at` 定義為 `onupdate=func.now()`（`app/database/base.py:48-54`）。PATCH 後 `updated_at` 是否推進、是否影響 `/sync`，本次未讀到相關測試佐證。
- `app/features/health/services/body_metric_service.py:388-391`、`393-420`、`422-429`：`_calculate_age`、`_calculate_tdee`、`_normalize_metric_fields` 為未使用 `self` 的實例方法（同檔 `_validate_calculated_capacity` 為 `@staticmethod`）。
- `app/features/health/services/body_metric_service.py:298`：建立時 `record_date` 未帶則用 `today_tpe()`；`record_date` 未限制不可為未來日期（未在 schema 或 Service 讀到此檢查）。
- `app/features/health/repositories/body_metric_log_repo.py:59-71`：`get_latest_log` docstring 為「用於自動繼承身高與活動量」，實際亦被 `GET /latest`、dashboard 使用。

## 待確認
- `BodyMetricService.create_log` / `update_log` 是否還有 endpoint 以外的呼叫者（測試或其他 Use Case），未做全域 grep。
- PATCH 更新後 `updated_at` 是否由 DB 或 ORM 實際推進（見觀察第 5 項），未讀相關 migration 與測試。
- `validate_date_range_order`、`validate_sync_cursor` 的具體規則（例如 `after_id` 缺 `since` 時的錯誤型別）只讀到呼叫端，未讀其實作。
- `GET /v1/sync-status` 端點的路由檔（`app/api/v1/endpoints/sync_status.py`）只確認存在，未讀其權限守衛細節。
- `app/api/v1/docs/health/body_metric.py` 的 OpenAPI 文案與 `responses` 內容未讀，圖中錯誤碼僅依程式碼拋出的例外推得。
- `get_repo`／`get_db` 的 session 生命週期與 rollback 行為只依 AGENTS.md 描述，未讀 `providers/core.py`。
