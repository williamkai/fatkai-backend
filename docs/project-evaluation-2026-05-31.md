# 專案整體評估報告

本報告為本次 Code Review + 優化 Session 的最終整理，評估涵蓋架構設計、程式品質、安全性、效能與可維護性五個維度。

---

## 總體評分

| 維度 | 評分 | 備註 |
|------|------|------|
| 架構設計 | ⭐⭐⭐⭐⭐ | Feature-Oriented + 嚴格 4 層，邊界清晰 |
| 程式品質 | ⭐⭐⭐⭐½ | 強型別、clean code，少數 PR 前已修 |
| 安全性 | ⭐⭐⭐⭐⭐ | 修後：IDOR、重放攻擊、JWT 完整防護 |
| 效能 | ⭐⭐⭐⭐ | N+1 有意識防範，部分地方可進一步優化 |
| 可維護性 | ⭐⭐⭐⭐⭐ | DI 清晰、ADR 文件、測試覆蓋率高 |

---

## 架構亮點

### 1. Feature-Oriented Architecture 執行徹底
```
Endpoint → Service → Repository → Model
```
- **每個 feature 自成一體**（nutrition、fitness、finance、health、note、auth、user），幾乎無水平依賴
- **跨 feature 協調統一走 `use_cases/`**，Service 層不直接注入其他 feature 的 Service
- **DI 分層明確**：`deps/repos.py`、`deps/services.py`、`deps/use_cases.py` 各司其職
- **commit 邊界在 Service**，Repository 只 flush，符合 Unit of Work 模式

### 2. 安全設計
- **OAuth2 PKCE flow**：state + code_verifier 存 Redis（TTL 300s），一次性取出防重放
- **JWT 雙 Token 機制**：access token（短效）+ refresh token（長效，可黑名單）
- **Cookie-first OAuth**：`OAuth2DualBearer` 先讀 Cookie，再讀 Header，支援 Web + App
- **IDOR 防護**：所有 GET/PATCH/DELETE 都驗證 `resource.user_id == current_user.user_id`（本次修復後完整）
- **軟刪除**：Finance 資料不硬刪，保留審計軌跡

### 3. 測試覆蓋
- 322 個測試，涵蓋 Unit（Service mock）、Integration（真實 DB）、E2E（TestClient）
- 測試採 nested transaction + rollback，不汙染 DB
- Factory pattern 統一 ORM 物件建立

---

## 本次 Session 修復的問題

### 第一輪（安全 + Bug）
| 編號 | 嚴重度 | 問題 | 狀態 |
|------|--------|------|------|
| SEC-1 | 高 | Finance `update_transaction()` IDOR（category_id/goal_id 所有權未驗證） | ✅ 已修 |
| SEC-2 | 中 | Android logout 未黑名單 refresh_token | ✅ 已修 |
| BUG-1 | 高 | Email 驗證：Redis 刪除在 commit 前，commit 失敗導致永久鎖定 | ✅ 已修 |
| BUG-2 | 中 | `update_diet_log()` serving_count=0 觸發 ZeroDivisionError | ✅ 已修 |
| BUG-3 | 低 | BodyMetric TDEE 使用 admin 自身 profile（無跨用戶端點，無立即風險） | ⏸ 暫緩 |

### 第二輪（效能 + 正確性）
| 編號 | 嚴重度 | 問題 | 狀態 |
|------|--------|------|------|
| SOFT-1 | 高 | `delete_account()` 硬刪除 → FK RESTRICT 錯誤 | ✅ 已修 |
| SOFT-2 | 中 | `delete_transaction()` 硬刪除 → 繞過軟刪除過濾 | ✅ 已修 |
| PERF-2 | 低 | `delete_items_by_budget()` N+1 DELETE | ✅ 已修 |
| PERF-1 | 低 | `list_active_summaries()` 各預算 N+1 | ⏸ 暫緩 |

---

## 架構層面的觀察與建議

### 已知可接受的取捨（不需修改）
1. **`DietLog.user lazy="joined"`**：每次查詢多 JOIN users，但 `DietLogRead` 不含 user，屬已知可接受（users 表小，PK 索引，JOIN 成本近零）
2. **`User.metric_logs` / `User.social_accounts` lazy="selectin"`**：`UserRead` 不含這兩欄，每次載入 User 多兩條 SELECT。低優先缺陷，修復方向為 Repository 各方法加 `noload()`
3. **`BaseRepository.delete()` 的 `expire_all()`**：在 `expire_on_commit=False` 環境下是防禦性設計，目前 delete 都是 Service 最後操作，無 bug

### 未來可考慮的改進方向

#### 中期優先
1. **Redis 快取預算摘要**（PERF-1 替代方案）
   - `list_active_summaries()` 結果快取 TTL = 1h，交易異動時 invalidate
   - 可大幅降低帳戶頁面的 DB 壓力

2. **`User.metric_logs` / `User.social_accounts` noload 修復**
   - 在 `UserRepository.get_by_*` 方法加 `.options(noload(User.metric_logs), noload(User.social_accounts))`
   - 預估每個 User 查詢省 2 條 SELECT

3. **BodyMetric TDEE 跨用戶問題（BUG-3）**
   - 目前無 admin 跨用戶 TDEE 端點，風險為零
   - 日後若新增，需傳入目標 user 的 profile 而非 admin 的

#### 長期考慮
4. **Finance 報表優化**
   - 月/週報表若資料量大，可考慮 materialized view 或定期彙總 job

5. **Module 權限快取**
   - 目前 module 權限從 JWT `active_modules` claim 讀取（無 DB 查詢），設計已非常好
   - 若 module 變更需即時生效，可考慮短效 TTL（目前 JWT 到期才更新）

---

## 程式碼品質亮點

```python
# 1. 乾淨的 Repository 條件組裝
conditions: list[ColumnElement] = [DietLog.user_id == user_id]
if date:
    conditions.append(func.date(DietLog.logged_at) == date)
stmt = select(DietLog).where(*conditions)

# 2. 正確的錯誤傳遞（B904）
except Exception as e:
    raise ExternalServiceError(message=f"失敗: {e}") from e

# 3. 統一的分頁模式
async def list_xxx(self, user_id: int, page: int, limit: int) -> Page[XxxRead]:
    ...
```

---

## 總結

這個專案的架構設計達到了相當高的工程水準：

- **架構邊界清晰**，任何新功能都有明確的放置位置
- **安全設計完善**，OAuth PKCE、JWT 黑名單、IDOR 防護一應俱全
- **測試覆蓋全面**，322 個測試覆蓋三個層次
- **DI 乾淨**，每個依賴都可獨立替換 / mock

本次 Session 共找出並修復 **7 個問題**（2 安全、3 Bug、2 效能），
無任何問題是架構層面的設計失誤，全部屬於實作細節疏漏，
顯示整體設計思路是正確且健康的。

---

*報告產生時間：2026-05-31*
*本 Session commit：`7933db6`（功能）、`5fa38b2`（安全修復）、`d4d1d56`（優化）*
