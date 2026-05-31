# 程式碼優化報告 — 2026-05-31

本次優化為第三輪 Code Review，聚焦效能與資料正確性。所有變更均在不破壞現有架構的前提下執行，並通過完整測試套件（322 tests）。

---

## 優化項目總覽

| 編號 | 類型 | 問題 | 影響範圍 | 狀態 |
|------|------|------|----------|------|
| PERF-2 | 效能 | `delete_items_by_budget()` N×DELETE 改為單一 bulk DELETE | finance_budget_repo.py | ✅ 已修復 |
| SOFT-1 | 正確性 | `FinanceAccount.delete()` 硬刪除 → FK RESTRICT 錯誤 | finance_account_service.py | ✅ 已修復 |
| SOFT-2 | 正確性 | `FinanceTransaction.delete()` 硬刪除 → 繞過軟刪除過濾邏輯 | finance_transaction_service.py | ✅ 已修復 |
| PERF-1 | 效能 | `list_active_summaries()` 各預算時間窗口不同造成 N+1 | finance_budget_repo.py | ⏸ 暫緩 |

---

## PERF-2：預算分類明細批次刪除

### 問題描述
`FinanceBudgetRepo.delete_items_by_budget()` 原先先 `SELECT` 所有 `FinanceBudgetItem`，再逐一呼叫 ORM `session.delete()`，造成 **1 SELECT + N DELETE** 的 SQL 請求。當預算有 20 個分類時，會觸發 21 條 SQL。

### 修復方式
改用 SQLAlchemy Core 的 `delete()` 語句，直接產生 `DELETE FROM finance_budget_items WHERE budget_id = ?`，共 **1 條 SQL**。

```python
# 修復前（N+1）
items = await self._get_items_by_budget(budget_id)
for item in items:
    await self.db.delete(item)

# 修復後（bulk DELETE）
stmt = sa_delete(FinanceBudgetItem).where(FinanceBudgetItem.budget_id == budget_id)
await self.db.execute(stmt)
```

### 安全性確認
- `FinanceBudgetItem` 無 `SoftDeleteMixin`，硬刪除符合業務語意（預算重設即全刪）
- 無 SQLAlchemy `cascade` 事件或 `before_delete` 鉤子，bulk DELETE 安全

### 影響範圍
僅 `app/features/finance/repositories/finance_budget_repo.py`，無 API 行為變化。

---

## SOFT-1：FinanceAccount 硬刪除 Bug（潛在 FK RESTRICT 錯誤）

### 問題描述
`FinanceAccountService.delete_account()` 呼叫 `account_repo.delete()`（硬刪除），但：

1. `FinanceAccount` 繼承 `SoftDeleteMixin`，設計意圖為軟刪除
2. `FinanceTransaction.account_id` 有 `ForeignKey(..., ondelete="RESTRICT")`
3. 若帳戶下存在任何交易記錄，硬刪除會觸發 DB FK 約束錯誤（`ForeignKeyViolationError`）
4. 所有帳戶查詢已過濾 `deleted_at.is_(None)`，硬刪除後資料消失（不可復原）

### 修復方式
新增 `BaseRepository.soft_delete()` 方法，`delete_account()` 改呼叫 `account_repo.soft_delete()`。

```python
# 修復前
await self.account_repo.delete(account.id)  # 硬刪除 → FK 錯誤風險

# 修復後
await self.account_repo.soft_delete(account.id)  # 軟刪除 → 安全
```

### 為何新增 `soft_delete()` 而非修改 `delete()`
`Exercise` 使用「智慧刪除」策略：無依賴時呼叫 `repo.delete()` 進行硬刪除（釋放空間），有依賴時才軟刪除。若將 `delete()` 改為自動軟刪除，會破壞 Exercise 的設計意圖。

因此選擇**新增** `soft_delete()` 方法讓 Service 明確選擇刪除語意。

### `BaseRepository.soft_delete()` 實作
```python
async def soft_delete(self, record_id: Any) -> bool:
    if not hasattr(self.model, "deleted_at"):
        raise exc.DatabaseError(message=f"模型 {self.model.__name__} 不支援軟刪除")
    stmt = (
        update(self.model)
        .where(self.model.id == record_id)
        .values(deleted_at=datetime.now(UTC))
        .execution_options(synchronize_session="fetch")
    )
    result: CursorResult = await self.db.execute(stmt)
    await self._save_to_db()
    self.db.expire_all()
    return result.rowcount > 0
```

### 影響範圍
- `app/shared/base_repository.py`：新增 `soft_delete()` 方法
- `app/features/finance/services/finance_account_service.py`：`delete_account()` 呼叫改為 `soft_delete()`
- 無 API 行為變化（回傳值相同）

---

## SOFT-2：FinanceTransaction 硬刪除 Bug

### 問題描述
`FinanceTransactionService.delete_transaction()` 呼叫 `transaction_repo.delete()`（硬刪除），但：

1. `FinanceTransaction` 繼承 `SoftDeleteMixin`
2. 所有交易查詢均過濾 `deleted_at.is_(None)`，設計上預期軟刪除
3. 硬刪除後資料消失，歷史記錄永久遺失；軟刪除保留審計痕跡

### 修復方式
`delete_transaction()` 改呼叫 `transaction_repo.soft_delete()`。

```python
# 修復前
await self.transaction_repo.delete(tx.id)

# 修復後
await self.transaction_repo.soft_delete(tx.id)
```

### 影響範圍
僅 `app/features/finance/services/finance_transaction_service.py`，無 API 行為變化。

---

## 暫緩項目

### PERF-1：`list_active_summaries()` N+1

**問題：** 每個預算有各自的起始日期（`start_date`）和週期（`period`），當前時間窗口計算邏輯在 Python 端逐一執行，無法用單一 SQL 批次計算各預算的實際花費。

**暫緩原因：**
- 每個預算的時間窗口（本月、本週、本年）在 Python 端計算，需要 n 次查詢
- 改用 DB 端計算需要複雜的條件 CASE WHEN，可讀性大降
- 此功能呼叫頻率較低，效能影響有限
- 日後若有效能需求，可考慮在 Redis 快取預算摘要（TTL = 1 小時）

---

## 修改檔案清單

| 檔案 | 變更描述 |
|------|----------|
| `app/shared/base_repository.py` | 新增 `soft_delete()` 方法；補 `datetime`、`UTC` import |
| `app/features/finance/repositories/finance_budget_repo.py` | `delete_items_by_budget()` 改 bulk DELETE；移除 `_get_items_by_budget()` 私有方法 |
| `app/features/finance/services/finance_account_service.py` | `delete_account()` 改呼叫 `soft_delete()` |
| `app/features/finance/services/finance_transaction_service.py` | `delete_transaction()` 改呼叫 `soft_delete()` |

---

## 測試結果

```
322 passed in 73.51s
```

所有原有測試通過，無 regression。
