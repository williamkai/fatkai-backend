# 記帳（Finance）模組學習指南

本文件說明 `fatkai-api` 記帳功能的後端架構、領域模型與 API，方便對照程式碼自學。實作位於：

- HTTP 路由：`app/api/v1/endpoints/finance/`
- 業務邏輯：`app/features/finance/`
- 枚舉常數：`app/shared/constants.py`（Finance 區塊）

所有路由掛在 **`/v1/finance`**（見 `app/api/v1/api.py`）。請求需 **登入**（`CurrentUser`）且使用者已開通 **`ModuleCode.FINANCE`** 模組（`require_module`）。

---

## 架構分層

```
HTTP Request
  → Endpoint（解析輸入、包裝 ResponseSchema）
    → Service（單一 feature 業務、寫入時 commit）
    → UseCase（跨 service/repo 聚合，如 Dashboard、報表）
      → Repository（SQL、僅 flush）
        → Model（ORM）
```

```mermaid
flowchart TB
  Client[Client]
  EP[endpoints_finance]
  SVC[services]
  UC[use_cases]
  REPO[repositories]
  DB[(PostgreSQL)]

  Client --> EP
  EP --> SVC
  EP --> UC
  SVC --> REPO
  UC --> SVC
  UC --> REPO
  REPO --> DB
```

| 子路徑 | 職責 | 主要邏輯層 |
|--------|------|------------|
| `/accounts` | 錢包／帳戶 CRUD、信用卡設定 | `FinanceAccountService` |
| `/categories` | 收支分類（系統預設 + 自訂） | `FinanceCategoryService` |
| `/transactions` | 記帳流水、餘額與目標進度 | `FinanceTransactionService` |
| `/budgets` | 預算模板與本期執行摘要 | `FinanceBudgetService` |
| `/goals` | 財務目標 CRUD | `FinanceGoalService` |
| `/dashboard` | 首頁聚合資料 | `GetFinanceDashboardUseCase` |
| `/reports` | 月報、趨勢 | `GetFinanceReportUseCase` |

靜態選項（帳戶類型、交易類型等）可由 `features/finance/schemas/options_schema.py` 的 `build_finance_options()` 組裝，對應 `shared.constants` 中的 StrEnum。

---

## 領域模型關係

```mermaid
erDiagram
  User ||--o{ FinanceAccount : owns
  User ||--o{ FinanceCategory : custom
  User ||--o{ FinanceTransaction : records
  User ||--o{ FinanceBudget : plans
  User ||--o{ FinanceGoal : targets

  FinanceAccount ||--o{ FinanceTransaction : account_id
  FinanceAccount ||--o{ FinanceTransaction : transfer_account_id
  FinanceCategory ||--o{ FinanceTransaction : category_id
  FinanceGoal ||--o{ FinanceTransaction : goal_id
  FinanceBudget ||--|{ FinanceBudgetItem : items
  FinanceCategory ||--o{ FinanceBudgetItem : category_id
  FinanceAccount ||--o| FinanceCreditCardSettings : credit_card
```

### FinanceAccount（帳戶）

| 欄位 | 說明 |
|------|------|
| `initial_balance` | 建立帳戶時設定的起始金額 |
| `current_balance` | **快取餘額**，由 `FinanceTransactionService` 在交易 CRUD 時維護，非每次從流水重算 |
| `account_nature` | `asset`（資產）或 `liability`（負債） |
| `account_type` | cash / bank / ewallet / credit_card / loan / investment / savings |

淨資產（Dashboard）= 資產帳戶 `current_balance` 加總 − 負債帳戶 `current_balance` 加總。

信用卡帳戶可 1:1 綁定 `FinanceCreditCardSettings`（額度、結帳日、繳款日、預設繳款帳戶），目前供 UI 使用，**不會**依結帳日自動拆帳。

### FinanceCategory（分類）

- `user_id = NULL` 且 `is_system = true`：系統預設分類（`bootstrap._init_finance_categories` 冪等建立）
- 使用者自訂：最多 **兩層**（父 + 子），子層 `category_type` 須與父層相同（`income` / `expense`）
- 系統分類不可修改或刪除

### FinanceTransaction（交易，核心）

- `amount` **永遠為正數**；方向由 `transaction_type` 決定
- `client_uuid`：離線同步用（Android）；Web 建立時由 schema 自動產生

| transaction_type | 語意 | 必填 | 對 current_balance 的影響 |
|----------------|------|------|---------------------------|
| `income` | 收入 | `category_id` | 主帳戶 +amount |
| `expense` | 支出 | `category_id` | 主帳戶 −amount |
| `transfer` | 轉帳 | `transfer_account_id`（≠ account_id） | 來源 −amount，目標 +amount |
| `adjustment` | 餘額校正 | 無 category | **直接設**主帳戶餘額 = amount |

可選 `goal_id`：建立時將 `amount` 累加至目標的 `current_amount`（見下方目標邏輯）。

**更新限制**：`account_id`、`transfer_account_id`、`transaction_type` 不可修改；需換帳戶或類型請刪除後重建。

### FinanceBudget + FinanceBudgetItem（預算）

- 預算為 **監控模板**：記支出時 **不會** 阻擋超支
- 摘要依本期內 `expense` 交易加總計算
- `period_type` + `billing_start_day` 決定「本期」：`utils/period_calc.get_current_period`
  - `monthly`：起算日 1~31（例：5 號 → 5/5~6/4）
  - `yearly`：起算「月份」1~12（例：4 月 → 4/1~隔年 3/31）

### FinanceGoal（目標）

- `current_amount` 僅由交易維護；`GoalUpdate` 不可手改
- `current_amount >= target_amount` 且 `status = active` 時自動改為 `completed`

---

## 交易與餘額流程（記一筆支出）

```mermaid
sequenceDiagram
  participant API as POST_transactions
  participant SVC as FinanceTransactionService
  participant REPO as TransactionRepository
  participant ACC as AccountRepository

  API->>SVC: create_transaction
  SVC->>SVC: _validate_create
  SVC->>REPO: create
  SVC->>SVC: _apply_balance multiplier=1
  SVC->>ACC: _delta_balance
  opt goal_id
    SVC->>SVC: _adjust_goal
  end
  SVC->>SVC: commit
```

**更新交易**（非 `adjustment`）：先 `_apply_balance(-1)` 回滾 → 更新 DB → 再 `_apply_balance(1)`。

**adjustment**：更新時直接設帳戶餘額為新 `amount`；**刪除時不回滾餘額**（無法還原校正前狀態）。

**刪除交易**：非 adjustment 回滾餘額；有 `goal_id` 則從目標扣回 `amount`；流水軟刪除。

---

## API 路徑一覽

基礎前綴：`/v1/finance`。回應格式為 `ResponseSchema[T]` 或 `PageResponseSchema[T]`。

### Accounts `/accounts`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/accounts/` | 列出所有帳戶 |
| POST | `/accounts/` | 建立帳戶（可含信用卡設定） |
| GET | `/accounts/{account_id}` | 單一帳戶詳情 |
| PATCH | `/accounts/{account_id}` | 更新帳戶 |
| DELETE | `/accounts/{account_id}` | 軟刪除帳戶（歷史交易保留） |

### Categories `/categories`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/categories/` | 列出系統 + 自訂分類（可篩 `category_type`） |
| POST | `/categories/` | 建立自訂分類 |
| GET | `/categories/{category_id}` | 單一分類 |
| PATCH | `/categories/{category_id}` | 更新自訂分類 |
| DELETE | `/categories/{category_id}` | 刪除自訂分類 |

### Transactions `/transactions`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/transactions/` | 分頁列表（帳戶、分類、類型、日期篩選） |
| POST | `/transactions/` | 建立交易（更新餘額／目標） |
| GET | `/transactions/{tx_id}` | 單筆交易 |
| PATCH | `/transactions/{tx_id}` | 更新交易（不可改帳戶／類型） |
| DELETE | `/transactions/{tx_id}` | 刪除交易並回滾影響 |

### Budgets `/budgets`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/budgets/` | 列出預算（可篩 `is_active`） |
| POST | `/budgets/` | 建立預算與分類明細 |
| GET | `/budgets/{budget_id}` | 單一預算 |
| GET | `/budgets/{budget_id}/summary` | 本期執行摘要（已用／剩餘／超支） |
| PATCH | `/budgets/{budget_id}` | 更新預算 |
| DELETE | `/budgets/{budget_id}` | 刪除預算與明細 |

### Goals `/goals`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/goals/` | 列出目標（可篩 `status`） |
| POST | `/goals/` | 建立目標 |
| GET | `/goals/{goal_id}` | 單一目標 |
| PATCH | `/goals/{goal_id}` | 更新目標（不含 current_amount） |
| DELETE | `/goals/{goal_id}` | 軟刪除目標 |

### Dashboard `/dashboard`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/dashboard/` | 淨資產、本月收支、最近交易、啟用預算摘要、進行中目標 |

### Reports `/reports`

| 方法 | 路徑 | 用途 |
|------|------|------|
| GET | `/reports/monthly` | 指定年月收支與分類占比 |
| GET | `/reports/trend` | 最近 N 個月收支趨勢 |

---

## 建議閱讀順序

1. `app/shared/constants.py` — Finance 相關 StrEnum
2. `app/features/finance/models/` — account → category → transaction → budget → goal → credit_card
3. `app/features/finance/services/finance_transaction_service.py` — `_apply_balance`、`_adjust_goal`
4. `app/features/finance/utils/period_calc.py`
5. `app/features/finance/services/finance_budget_service.py` — `_build_summary`
6. `app/features/finance/use_cases/` + 對應 endpoint
7. `app/features/finance/repositories/finance_transaction_repo.py` — 聚合查詢

DI 組裝：`app/api/dependencies/providers/services.py`、`use_cases.py`。

---

## 常見踩雷

| 情境 | 說明 |
|------|------|
| `adjustment` 刪除 | 不會回滾 `current_balance`，因校正語意是「設成某值」而非加減 |
| 預算超支 | 僅在 summary／dashboard 顯示 `is_over_budget`，建立支出不會被 API 拒絕 |
| Dashboard 本月 vs 預算本期 | Dashboard 用 **日曆月（UTC）**；預算用 **滾動期**（`billing_start_day`） |
| 改交易帳戶 | PATCH 不支援改 `account_id`／`transaction_type`，需刪除重建 |
| 刪除帳戶 | 軟刪除帳戶，底下交易仍保留供歷史查詢 |
| 目標進度 | 有 `goal_id` 的交易會加減 `current_amount`；與交易類型無關（實作上皆加 amount） |

---

## 操作對照表

| 使用者操作 | API | 核心函式 |
|-----------|-----|----------|
| 新增錢包 | `POST /v1/finance/accounts/` | `FinanceAccountService.create_account` |
| 記支出 | `POST /v1/finance/transactions/` | `FinanceTransactionService.create_transaction` |
| 看本月花多少 | `GET /v1/finance/dashboard/` | `GetFinanceDashboardUseCase.execute` |
| 看預算是否超支 | `GET /v1/finance/budgets/{id}/summary` | `FinanceBudgetService._build_summary` |
| 月報表 | `GET /v1/finance/reports/monthly` | `GetFinanceReportUseCase.get_monthly_report` |
