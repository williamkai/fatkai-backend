# 已知設計決策與審查備忘

> 此文件記錄 Code Review 過程中「看起來像問題但其實不是」或「已知取捨」的設計決策，
> 避免未來重複調查或誤改。每個條目都說明「為什麼不動」。

---

## 1. 禁止對同一 AsyncSession 的查詢使用 `asyncio.gather()`

**位置：** `app/database/postgres.py`、所有 Repository、`app/use_cases/`

**背景：**
整個 API 採用「一個 request = 一個 AsyncSession」架構，所有 Repository 透過 `get_repo()` 工廠共用同一條 asyncpg 連線。

**問題：**
asyncpg 連線是**單工**（single-pipeline）的，同一個 session 上同時執行兩個 `await db.execute()` 會觸發：
```
asyncpg.exceptions.InterfaceError: cannot perform operation: another operation is in progress
```

**關鍵陷阱：**
Unit test 全是 `AsyncMock`，`gather` 在測試中完全不會報錯，只有打真實 DB 才會崩潰。

**規則：**
- ✅ `asyncio.gather()` 可用於：Redis pipeline、外部 HTTP 請求、不同連線資源
- ❌ 絕對不可用於：同一 session 的 Repo 查詢（即使 Repo 方法看起來是獨立的）

**若未來真的需要並發查詢：**
需評估 multiple session（每個 query 開獨立 session）或 read replica 架構，不是簡單加 gather 可解決的。

---

## 2. `FinanceAccount.transactions lazy="selectin"` 不是真實問題

**位置：** `app/features/finance/models/finance_account.py`、`app/features/finance/repositories/finance_account_repo.py`

**看起來像問題的原因：**
`FinanceAccount` model 上 `transactions` 設定 `lazy="selectin"`，若每次查 FinanceAccount 都自動帶出所有 transaction，將造成嚴重效能問題。

**為什麼不是問題：**
`FinanceAccountRepository` 的**每一個**查詢方法都明確加了：
```python
.options(noload(FinanceAccount.transactions), noload(FinanceAccount.transfer_transactions))
```
model 上的 `lazy="selectin"` 永遠被 Repo 層 `noload()` override，實際上從不觸發。

**結論：** 不需修改，model 上的 lazy 設定是死碼，由 Repo 層完全控制。

---

## 3. `User.metric_logs` 和 `User.social_accounts lazy="selectin"` — 已知低優先缺陷

**位置：** `app/features/user/models/user.py`、`app/features/user/repositories/user_repo.py`

**問題描述：**
- `User.metric_logs` 和 `User.social_accounts` 設定 `lazy="selectin"`
- `UserRead` schema **不包含**這兩個欄位，資料完全沒被使用
- `UserRepository` 的各查詢方法沒有 `noload()`，所以每次載入 User 都會多跑兩條 SELECT
- 影響場景：login、refresh_token、get_me、admin 使用者列表

**為什麼暫不修復：**
- `metric_logs` 資料量小（每天最多一筆）、`social_accounts` 通常零到數筆
- 效能衝擊極小，不會造成任何功能問題
- 目前無 user delete endpoint，ORM cascade 從未觸發（DB 層 `ondelete="CASCADE"` 覆蓋）

**若未來需要修復（有效能壓力時）：**
在 `UserRepository` 各方法的 `.options()` 加上：
```python
noload(User.metric_logs), noload(User.social_accounts)
```
參考 `FinanceAccountRepository` 的做法。

---

## 4. `DietLog.user lazy="joined"` — 已知可接受的取捨

**位置：** `app/features/nutrition/models/diet_log.py`

**問題描述：**
`DietLog.user` 設定 `lazy="joined"`，`search_logs` / `get_logs_by_date` 每次查詢都會 JOIN users 表，
但 `DietLogRead` schema 不含 user 資訊，JOIN 結果完全沒被使用。

**為什麼不修復：**
- users 表小（一個 user 一筆），且 `users.id` 是 PK（有索引）
- PostgreSQL JOIN 小表成本幾乎為零
- 若未來 admin 功能需要 `log.user` 資料，此設定反而直接可用
- 修復需在所有 DietLog 查詢加 `noload(DietLog.user)`，改動多但收益幾乎為零

---

## 5. `BaseRepository.delete()` 的 `expire_all()` — 有意為之的防禦性程式碼

**位置：** `app/shared/base_repository.py`（約第 91 行）

**看起來多餘的原因：**
`AsyncSessionLocal` 設定 `expire_on_commit=False`，commit 後物件不自動失效，所以 `expire_all()` 在 delete 後看起來多此一舉。

**為什麼不動：**
- 目前所有 Service 的 delete 流程中，`repo.delete()` 之後就直接 `session.commit()`，後面不再存取任何物件，所以 `expire_all()` 沒有任何副作用
- 這是在 `expire_on_commit=False` 環境下，主動讓被刪物件失效的防禦性設計
- `BaseRepository` 是所有 feature 的基底，輕易修改風險高，收益為零

---

## 6. `_get_authorized_food` 在多處重複 — 架構可接受的成本

**位置：** `app/features/nutrition/services/`（多個 service 檔案）

**看起來違反 DRY 的原因：**
同樣的 `_get_authorized_food()` 邏輯在多個 service 中重複出現。

**為什麼不合併：**
- 業務需求各 service 皆需獨立驗證食物存取權限（IDOR 防護）
- 合併成 mixin 或共用函式會破壞 Feature-Oriented 架構的邊界
- 重複是業務需求而非設計失誤，屬 **可接受的架構成本**

---

*最後更新：2026-05-31，Code Review 完成後整理*
