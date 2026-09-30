# finance 功能流程
來源檔案：
- `CONTEXT.md`（Finance 段）、`AGENTS.md`
- `app/api/v1/endpoints/finance/__init__.py`、`accounts.py`、`transactions.py`、`budgets.py`、`goals.py`、`dashboard.py`、`reports.py`
- `app/features/finance/services/finance_transaction_service.py`、`finance_account_service.py`、`finance_budget_service.py`、`finance_goal_service.py`
- `app/features/finance/use_cases/close_finance_account_use_case.py`、`partition_finance_account_use_case.py`、`finance_dashboard_use_case.py`、`finance_report_use_case.py`
- `app/features/finance/utils/`（`linked_goal_sync.py`、`numeric.py`、`budget_period.py`、`budget_category.py`、`account_hierarchy.py`、`transaction.py`）與 `app/features/finance/constants.py`
- `app/features/finance/repositories/finance_transaction_repo.py`、`finance_account_repo.py`（僅 `lock_accounts_for_update_ordered` 附近）
- `app/features/finance/models/finance_credit_card_settings.py`、`app/features/finance/schemas/transaction_schema.py`（`client_uuid` 相關片段）
- `app/api/dependencies/providers/services.py`、`use_cases.py`、`app/api/dependencies/guards/permissions.py`（`require_module`）
- `docs/adr/0005-finance-account-hierarchy.md`、`docs/decisions/known-design-decisions.md`（第 3、17、18、19 節與 R-036、R-052 列）

## 概觀
- finance 負責個人記帳：Account、Transaction、Category、Budget（含 budget item）、Goal，以及 Dashboard 與報表。
- 核心資料表：`finance_accounts`、`finance_transactions`、`finance_categories`、`finance_budgets`、`finance_budget_items`、`finance_goals`、`finance_credit_card_settings`。
- 整個 `/finance` router 掛 `require_module(ModuleCode.FINANCE)`；`category-defaults` 刻意只需登入，不掛此 guard（見 `endpoints/finance/__init__.py`）。
- `current_balance` 是快取欄位，由 `FinanceTransactionService` 在寫入交易時同步維護；Goal 進度取自綁定 Account 的餘額。
- Decimal 精度：金額以 `Numeric(14,2)` 儲存，寫入前經 `normalize_finance_amount`（`decimal_round(to_decimal(value), 2)`），並以 `finance_amount_fits` 檢查不超過 `FINANCE_AMOUNT_MAX`。
- 交易流程使用 `FinanceTransactionType` 的 `income`、`expense`、`transfer`、`adjustment_add`、`adjustment_sub`（見 `_stored_balance_deltas`）。

## 1. 建立交易（收入／支出／轉帳）
`POST /v1/finance/transactions/`，endpoint 呼叫 `FinanceTransactionService.create_transaction`；同一個 `_create_transaction_uncommitted` 也被 Close／Partition 兩個 Use Case 重用。

```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant SV as TransactionService
    participant TR as TransactionRepo
    participant AR as AccountRepo
    participant CR as CategoryRepo
    participant GR as GoalRepo
    EP->>SV: create_transaction(user_id, obj_in)
    SV->>TR: get_by_user_and_client_uuid
    alt client_uuid 已存在
        TR-->>SV: 既有交易
        Note over SV: 不鎖帳戶 不重跑驗證 不重複套用餘額
    else 新的 client_uuid
        SV->>AR: lock_accounts_for_update_ordered<br/>(account_id 升序)
        AR-->>SV: locked accounts
        Note over SV: 缺少任一帳戶則 FinanceAccountArchivedError
        SV->>CR: get_by_user_and_id_for_update
        Note over SV: 檢查類型與分類 幣別相同
        SV->>TR: create (begin_nested)
        alt IntegrityError
            SV->>TR: 以 client_uuid 回查
            Note over SV: 查到即回傳 查不到則<br/>ConflictError 或 NotFoundError
        end
        SV->>SV: _apply_balance(multiplier=1)
        SV->>AR: update_instance current_balance
        SV->>GR: 查綁定此帳戶的目標
        SV->>GR: update_instance 同步 current_amount 與 status
    end
    SV->>TR: _get_authorized_tx 重讀
    SV->>SV: TransactionRead.model_validate
    SV->>SV: session.commit 一次
    SV-->>EP: TransactionRead
```

- 餘額增量由 `_stored_balance_deltas` 計算：income 加來源、expense 減來源、transfer 來源減目標加，皆為「現金流方向」；再由 `_cashflow_to_stored` 依 `account_nature` 轉換，Liability 帳戶的 `current_balance` 是欠款，方向相反。`adjustment_add`／`adjustment_sub` 直接加減 stored 值。
- 寫入前 `_apply_stored_deltas` 先對所有參與帳戶做範圍檢查（`finance_amount_fits`）與負債不得低於零檢查，全部通過才寫入，轉帳不會只寫一半。
- 驗證重點（`_validate_create`）：非 transfer 不可帶 `transfer_account_id`；transfer 必帶且不可等於來源、雙方幣別須相同；income／expense 必須有 `category_id` 且分類類型相符。
- 鎖定順序固定為 Account 先、Category 後，且 Account 依 id 升序，避免死鎖（程式註解引用 known-design §34）。
- 冪等：`client_uuid` 為 `TransactionCreate` 欄位（預設 `uuid4`）；先查後建，`begin_nested` savepoint 內建立，撞唯一約束時再回查。若該 UUID 屬於其他使用者，owner-scoped 查不到且撞 `ix_finance_transactions_client_uuid`，回 `ConflictError`。已刪除的交易重送時回傳 tombstone（`deleted_at` 不為 None）。
- commit 責任：公開方法 `create_transaction` 在最後 commit 一次；`_create_transaction_uncommitted` 只 flush，供 Use Case 組合。
- 更新（`PATCH /{tx_id}`）與刪除（`DELETE /{tx_id}`）：先鎖交易與帳戶，`update_transaction` 將「回滾舊增量」與「套用新增量」合併成淨差額後再檢查一次；`delete_transaction` 以 `_apply_balance(multiplier=-1)` 回滾後 `soft_delete`，各自 commit 一次。
- 信用卡設定：不在交易流程內。`credit_card_settings` 於 `POST /accounts/` 建立帳戶時由 `FinanceAccountService._create_account_uncommitted` 呼叫 `cc_settings_repo.upsert_by_account_id`；`PATCH /accounts/{id}` 亦可 upsert 或刪除。僅信用卡帳戶可設定，且子帳不支援。這些設定僅為 UI 資料，後端不會據此自動扣款或拆帳（known-design 第 3 節、`credit_limit` 不強制）。繳信用卡款＝一筆 transfer（付款帳戶到信用卡帳戶），會降低欠款。

## 2. 帳戶關閉與分割
關閉：`POST /v1/finance/accounts/{account_id}/close`（`DELETE /accounts/{account_id}` 以空的 `AccountClose()` 走同一個 Use Case）。分割：`POST /v1/finance/accounts/{account_id}/partition`。

### 2a. CloseFinanceAccountUseCase
```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant UC as CloseUseCase
    participant AS as AccountService
    participant TS as TransactionService
    participant GS as GoalService
    participant DB as Session
    EP->>UC: execute(user_id, account_id, AccountClose)
    UC->>AS: _get_authorized_account
    UC->>AS: _assert_account_closeable<br/>(account, parent_id, transfer_to)
    Note over AS: 依 id 升序鎖定整個 close graph<br/>缺漏則 FinanceAccountArchivedError<br/>仍有未封存子帳則 BusinessError
    alt 有 parent_id 即子帳
        Note over UC: transfer_to 只能是母帳<br/>餘額大於 0 則子帳轉回母帳<br/>餘額小於 0 則母帳撥款補足
        UC->>TS: _create_transaction_uncommitted (transfer)
    else 頂層且有 transfer_to 且餘額大於 0
        Note over UC: 資產從待封存帳戶流出<br/>負債只能合併到其他負債<br/>方向為目標負債到待封存
        UC->>TS: _create_transaction_uncommitted (transfer)
    end
    UC->>GS: _soft_delete_linked_goals_uncommitted
    UC->>AS: _soft_delete_account_uncommitted
    UC->>DB: commit 一次
    UC-->>EP: True
```

- 前置檢查集中在 `_assert_account_closeable` 與 `_transfer_*` 私有方法；轉帳一律重用 `_create_transaction_uncommitted`，不複製業務規則。
- 頂層且 `transfer_to` 為 None 時不轉帳，直接軟刪除（可不轉出直接封存）。
- 封存後歷史交易保留；參與帳戶只要有一個已封存，交易 PATCH／DELETE 會因 `FinanceAccountArchivedError` 被拒，需先 `POST /accounts/{id}/reactivate`（`FinanceAccountService.reactivate_account`，鎖定含封存帳戶，不自動恢復歷史 Goal）。

### 2b. PartitionFinanceAccountUseCase
```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant UC as PartitionUseCase
    participant AS as AccountService
    participant TS as TransactionService
    participant AR as AccountRepo
    participant DB as Session
    EP->>UC: execute(user_id, parent_id, AccountPartition)
    UC->>AS: _validate_parent_for_child_create
    Note over AS: 鎖父帳 僅一層 不可為信用卡或貸款<br/>父帳不可已有未封存 Goal
    Note over UC: allocate_amount 大於父帳 current_balance 則 BusinessError
    UC->>AS: _create_account_uncommitted (initial_balance 0)
    Note over AS: 子帳沿用父帳類型 性質 幣別
    opt allocate_amount 大於 0
        UC->>TS: _create_transaction_uncommitted<br/>(transfer 父帳到子帳)
    end
    UC->>AR: get_by_user_and_id
    UC->>AS: _to_read
    UC->>DB: commit 一次
    UC-->>EP: AccountRead
```

- 子帳餘額一律從 0 開始，撥款是內部 transfer，family total 不變（ADR-0005；`family_balance = 父帳 current_balance + 子帳加總`，見 `compute_family_balance`）。
- 「建子帳 + 撥款」在同一交易內，失敗會一起回滾（known-design 第 18 節第 11 點說明此為避免前端兩次 commit 留下空子帳）。

## 3. 預算與目標
預算：`/v1/finance/budgets/`（`POST /` 建立、`GET /{budget_id}/summary` 單筆摘要、`GET /summaries` 全部啟用中摘要）。目標：`/v1/finance/goals/`。兩者都由單一 Service 處理，與交易無直接耦合，故以序列圖呈現「事後計算」。

### 3a. 預算摘要
```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant BS as BudgetService
    participant BR as BudgetRepo
    participant CR as CategoryRepo
    participant TR as TransactionRepo
    EP->>BS: get_budget_summary(user_id, budget_id)
    BS->>BR: get_by_user_and_id
    BS->>BS: get_current_period(period_type, billing_start_day)
    Note over BS: 以 TPE 時區半開區間 [start, end+1 天)
    BS->>CR: list_direct_child_ids_by_parent_ids
    Note over BS: build_budget_category_rollup_ids<br/>父分類展開為自己加子分類
    BS->>TR: sum_by_categories_grouped (單次 GROUP BY)
    alt 無 item 且有 total_limit_amount
        BS->>TR: sum_by_type_and_period (全部 expense)
    end
    BS-->>EP: BudgetSummaryRead
```

- `create_budget`：先以 `client_uuid` 冪等回查；`_prepare_budget_items` 批次鎖定並驗證分類（必須存在、屬於使用者、為支出分類、父子分類不可同時出現於同一預算）；建立 Budget 與 items 後 commit 一次。`update_budget` 傳 `items` 時為全量替換（先 `delete_items_by_budget` 再建立）。
- 預算不參與交易建立；超支僅在摘要以 `is_over_budget`、`is_over_total` 呈現。
- 建立與更新預算的 endpoint 注入 `FinanceBudgetWriteRateLimitDep`（`budgets.py` 內可見）。

### 3b. 目標與交易的關聯
```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant GS as GoalService
    participant AR as AccountRepo
    participant GR as GoalRepo
    participant TS as TransactionService
    EP->>GS: create_goal(user_id, GoalCreate)
    GS->>GR: get_by_user_and_client_uuid
    GS->>AR: get_by_user_and_id_for_update (linked_account_id)
    Note over GS: 帳戶須未封存 非負債 為葉子帳戶<br/>同帳戶不可已有未封存目標
    GS->>GS: build_linked_goal_sync_update
    GS->>GR: create (begin_nested)
    GS->>GS: commit 一次
    Note over TS: 之後每次交易寫入餘額
    TS->>GR: list_active_or_completed_linked_to_account_for_update
    TS->>GR: update_instance current_amount 與 status
```

- Goal 透過必填的 `linked_account_id` 綁定葉子帳戶；交易不再帶 `goal_id`（CONTEXT.md 與 known-design 第 19 節說明 `goal_id` 已於 2026-07-08 移除）。
- 同步規則在 `build_linked_goal_sync_update`：`current_amount` 取綁定帳戶餘額；`active` 達標轉 `completed`，`completed` 未達標轉回 `active`，`archived` 不自動變更。
- 讀取時 `_apply_linked_account_overrides` 也以綁定帳戶餘額覆蓋 `current_amount` 與 `status`。
- 封存帳戶時 `CloseFinanceAccountUseCase` 連動軟刪除該帳戶未封存目標。

## 4. Dashboard 與報表
Dashboard：`GET /v1/finance/dashboard/`。報表：`GET /v1/finance/reports/monthly`、`GET /v1/finance/reports/trend`。皆為唯讀 Use Case，不 commit。

### 4a. GetFinanceDashboardUseCase
```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant UC as DashboardUseCase
    participant AS as AccountService
    participant TR as TransactionRepo
    participant BS as BudgetService
    participant GS as GoalService
    EP->>UC: execute(user_id)
    UC->>UC: _current_tpe_month_bounds
    UC->>AS: list_account_reads
    Note over AS: 單一 list_by_user 查詢<br/>於記憶體組 parent 與 children
    UC->>UC: _net_worth 只加總頂層 family_balance
    UC->>TR: sum_by_type_and_period (income)
    UC->>TR: sum_by_type_and_period (expense)
    UC->>TR: get_recent_by_user (limit 5)
    UC->>BS: list_active_summaries
    UC->>GS: list_active_goals
    UC-->>EP: FinanceDashboard
```

- 淨值：頂層帳戶的 `family_balance`，資產為正、負債為負；子帳已包含在母帳 family 內，故略過（`_net_worth`）。
- 本月邊界以台北時區半開區間定義；金額以 `decimal_round(..., 2)` 處理，`monthly_balance = income - expense`。
- 避免 N+1：帳戶清單單次查詢後於記憶體組階層（程式註解說明也為避免並行寫入造成 family_balance 不一致）；交易 repo 以 `_read_opts()` 預載 account、category、transfer_account。
- 限制（如實記錄）：`list_active_summaries` 對每個啟用中預算迴圈呼叫 `_build_summary`，每個預算各有數次查詢，屬於「每預算一組批次查詢」，並非整體單次查詢；`list_active_goals` 迴圈呼叫 `_to_read`，且無分頁（known-design 的 R-052 也記錄此點）。

### 4b. GetFinanceReportUseCase
```mermaid
sequenceDiagram
    participant EP as Endpoint
    participant UC as ReportUseCase
    participant TR as TransactionRepo
    participant CR as CategoryRepo
    EP->>UC: get_monthly_report(user_id, year, month)
    UC->>TR: sum_by_category_breakdown (income)
    UC->>TR: sum_by_category_breakdown (expense)
    UC->>CR: get_by_ids_for_user (批次 收入分類)
    UC->>CR: get_by_ids_for_user (批次 支出分類)
    UC-->>EP: MonthlyReport
    EP->>UC: get_trend_report(user_id, months)
    UC->>TR: monthly_trend (income)
    UC->>TR: monthly_trend (expense)
    Note over UC: 以 dict 合併並補零月份
    UC-->>EP: TrendReport
```

- 月報：依分類 GROUP BY 取得金額，再以 `_build_breakdown` 對分類做一次批次查詢（`get_by_ids_for_user`），沒有迴圈查詢；查不到分類顯示為「未分類」。
- 趨勢：`monthly_trend` 先將 `transaction_at` 轉為台北時區再 `extract` 年月後 GROUP BY，避免 UTC 月界偏移；缺漏月份補 0。
- 所有聚合查詢皆篩 `deleted_at IS NULL` 與 `[start, end)` 半開區間。
- 佔比 `percentage` 在最後輸出時轉為 float（僅顯示用途），金額本身維持 Decimal。

## 待確認
- 各 repository 中 `get_by_ids_for_user`、`list_by_user`（Account）、Goal `list_active_by_user` 的 loader 與查詢細節未逐一讀取，「單一查詢」的說法僅依 Service／Use Case 註解與呼叫方式。
- 只讀了 `budgets.py` 中 rate limit 的 grep 結果（建立、更新有注入 `FinanceBudgetWriteRateLimitDep`），未確認其他 finance 寫入端點（交易、帳戶、目標）是否另有 rate limit。
- `finance_category_service.py`、`categories.py`、`category_defaults.py` 未納入圖中（不在指定的四個流程內）。
- `FinanceSyncStatusRepo` 與各 `/sync` 端點只在 Service 層略讀，未畫圖。
- `TransactionCreate` 其餘驗證（金額上下限、幣別 `TWD` 限制等）僅讀到 `client_uuid` 與 `normalize_fields_by_transaction_type` 片段。
