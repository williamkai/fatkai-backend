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

## 2. Finance relationship — `lazy="raise"` + Repo explicit loaders

**位置：** `app/features/finance/models/`、`app/features/finance/repositories/`

**現行做法：**
- Model 一律 `lazy="raise"`，禁止隱式 JOIN / selectin。
- 同模組共用 loader 放 [`_loaders.py`](app/features/finance/repositories/_loaders.py)：`account_scalar_opts()`、`category_scalar_opts()`、`cc_settings_scalar_opts()`。
- 各 repo class 底部 `_read_opts()` / `_scalar_opts()` 組合巢狀 joinedload / selectinload：
  - `FinanceAccountRepository._read_opts()`：joinedload `credit_card_settings`，noload `transactions`
  - `FinanceTransactionRepository._read_opts()`：joinedload `account` / `category` / `transfer_account`（巢狀 scalar opts）
  - `FinanceCategoryRepository._read_opts()`：parent + children 樹（巢狀 `category_scalar_opts`）
  - `FinanceBudgetRepository._read_opts()`：selectinload `items` + joinedload `category`
  - `FinanceGoalRepository._read_opts()`：joinedload `linked_account`（巢狀 `account_scalar_opts`）
- 寫入路徑（`get_by_user_and_id_for_update`、goal 交易同步）使用 `_scalar_opts()`，不預載關聯。
- create 後序列化需 re-fetch（`get_by_user_and_id`），不可依賴 `session.refresh()` 帶出 relationship。

**若未來需要關聯資料：** 在對應 repo 方法新增專用 loader，勿恢復 model 層 joined/selectin。

---

## 3. User relationship — `lazy="raise"` + Repo explicit loaders

**位置：** `app/features/user/models/`、`app/features/user/repositories/`

**背景（重構觸發）：**
原先 relationship 多半未顯式設定 `lazy`，或在 `User` 上設 `lazy="joined"` / `lazy="selectin"`。整理筆記與 code review 時發現：查其他 feature（如健身 `WorkoutSession`）也會被動載入 User → profile、role、module_access 等用不到的關聯。載入邊界綁在 Model 而非查詢情境，屬架構層技術債。

**決策：**
- Model 一律 `lazy="raise"`，禁止隱式 JOIN / selectin / 懶載入。
- 每次查詢由 Repo 用 `.options(*_xxx_opts())` 明確宣告 graph。
- loader 放置與命名規則見 `.cursor/rules/sqlalchemy-loaders.mdc`。

**現行做法：**
- 同模組共用 loader：[`_loaders.py`](app/features/user/repositories/_loaders.py) 的 `user_scalar_opts()`（完全不載入任何 User relationship）。
- `UserRepository` class 底部私有 loader：
  - `_full_opts()`：joinedload role + profile，selectinload module_access（含 module），noload metric_logs / social_accounts
  - `_profile_only_opts()`、`_module_access_opts()`：按方法契約裁切
- `get_by_id` / `get_by_email` 用 `user_scalar_opts()`；登入路徑 `get_by_username` 用 `_full_opts()`。
- 跨 feature 範例：`WorkoutSessionRepository._session_detail_opts()` 使用 `noload(WorkoutSession.user)`，避免查訓練細節時載入 User graph。

**若未來需要關聯資料：** 在對應 repo 方法新增或調整 loader，勿恢復 model 層 joined/selectin。

---

## 4. `DietLog` / `FoodItem` relationship — `lazy="raise"` + Repo explicit loaders

**位置：** `app/features/nutrition/models/`、`app/features/nutrition/repositories/`

**現行做法：**
- Model 一律 `lazy="raise"`，禁止隱式 JOIN / selectin。
- `DietLogRepository._read_opts()`：`noload(user)` + `noload(food_item)`（`DietLogRead` 僅用 snapshot scalar）。
- `FoodItemRepository._scalar_opts()`：noload 所有 relationship（`FoodRead` 僅用 scalar；列表查詢避免多查 `file_resources` / `users`）。

**若未來需要關聯資料：** 在對應 repo 方法新增專用 loader（如 `_with_user_opts`、`_detail_opts` 含 `selectinload(images)`），勿恢復 model 層 joined/selectin。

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

*最後更新：2026-06-25，relationship loader 重構後整理*
