<!-- 此檔由 scripts/gen_er_diagrams.py 產生，請勿手動修改；重跑：make diagrams-er -->
# ER 圖：finance

- 本 feature 的表：`finance_accounts`、`finance_budget_items`、`finance_budgets`、`finance_categories`、`finance_credit_card_settings`、`finance_goals`、`finance_transactions`
- 跨 feature 參照（僅列主鍵）：`users`（user）

```mermaid
erDiagram
    finance_accounts {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        VARCHAR(100) name "帳戶名稱"
        VARCHAR(30) account_type "帳戶類型 (cash/bank/ewallet/credit_card/loan/investment/savings)"
        VARCHAR(20) account_nature "帳戶性質 (asset/liability)"
        VARCHAR(3) currency "幣別"
        NUMERIC(14__2) initial_balance "初始餘額"
        NUMERIC(14__2) current_balance "目前餘額快取"
        TEXT note "備註"
        INTEGER parent_id FK "父層帳戶 ID（容器總覽）"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    finance_budget_items {
        INTEGER id PK "主鍵ID"
        INTEGER budget_id FK "預算ID"
        INTEGER category_id FK "分類ID"
        NUMERIC(14__2) limit_amount "分類預算上限"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    finance_budgets {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        VARCHAR(100) name "預算名稱"
        VARCHAR(20) period_type "預算週期類型 (monthly/yearly)"
        INTEGER billing_start_day "每期起算值（monthly為日期1~31；yearly為月份1~12）"
        NUMERIC(14__2) total_limit_amount "總預算上限"
        BOOLEAN is_active "是否啟用"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    finance_categories {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID (NULL 代表系統預設分類)"
        INTEGER parent_id FK "父層分類ID"
        VARCHAR(100) name "分類名稱"
        VARCHAR(20) category_type "分類類型 (income/expense)"
        VARCHAR(1000) icon "圖示"
        VARCHAR(100) color "顏色"
        INTEGER sort_order "排序"
        BOOLEAN is_system "是否為系統預設分類"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    finance_credit_card_settings {
        INTEGER id PK "主鍵ID"
        INTEGER account_id FK, UK "信用卡帳戶ID"
        NUMERIC(14__2) credit_limit "信用額度"
        INTEGER billing_day "每月結帳日"
        INTEGER payment_due_day "每月繳款截止日"
        INTEGER default_payment_account_id FK "預設繳款帳戶ID"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
    }
    finance_goals {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        VARCHAR(100) name "目標名稱"
        NUMERIC(14__2) target_amount "目標金額"
        NUMERIC(14__2) current_amount "目前進度快取（= 綁定葉子帳戶餘額）"
        INTEGER linked_account_id FK "綁定葉子帳戶 ID（必填；目標進度 = 帳戶餘額）"
        DATE target_date "目標日期"
        VARCHAR(20) status "目標狀態 (active/completed/archived)"
        TEXT note "備註"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    finance_transactions {
        INTEGER id PK "主鍵ID"
        INTEGER user_id FK "使用者ID"
        INTEGER account_id FK "主要影響帳戶ID"
        INTEGER category_id FK "收支分類ID"
        VARCHAR(20) transaction_type "交易類型 (income/expense/transfer/adjustment_add/adjustment_sub)"
        NUMERIC(14__2) amount "交易金額，永遠存正數"
        TIMESTAMP_WITH_TIME_ZONE transaction_at "交易時間"
        VARCHAR(300) merchant "商家或交易對象"
        VARCHAR(1000) description "交易描述"
        TEXT note "備註"
        INTEGER transfer_account_id FK "轉帳對方帳戶ID"
        TIMESTAMP_WITH_TIME_ZONE created_at "建立時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE updated_at "最後更新時間 (UTC)"
        TIMESTAMP_WITH_TIME_ZONE deleted_at "刪除時間 (NULL 代表未刪除)"
        UUID client_uuid UK "客戶端UUID (App離線生成，同步冪等鍵)"
    }
    users {
        INTEGER id PK "主鍵ID"
    }
    finance_accounts }o--o| finance_accounts : "parent_id"
    finance_accounts }o--|| users : "user_id"
    finance_budget_items }o--|| finance_budgets : "budget_id"
    finance_budget_items }o--|| finance_categories : "category_id"
    finance_budgets }o--|| users : "user_id"
    finance_categories }o--o| finance_categories : "parent_id"
    finance_categories }o--o| users : "user_id"
    finance_credit_card_settings |o--|| finance_accounts : "account_id"
    finance_credit_card_settings }o--o| finance_accounts : "default_payment_account_id"
    finance_goals }o--|| finance_accounts : "linked_account_id"
    finance_goals }o--|| users : "user_id"
    finance_transactions }o--o| finance_accounts : "transfer_account_id"
    finance_transactions }o--o| finance_categories : "category_id"
    finance_transactions }o--|| finance_accounts : "account_id"
    finance_transactions }o--|| users : "user_id"
```
