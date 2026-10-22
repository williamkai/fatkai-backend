# 整合測試架構

本文件說明 fatkai-api 的目標測試生命週期。它的核心目的不是讓測試「剛好會過」，而是讓失敗位置可辨識、案例彼此隔離，並確保測試資料庫結構真的能由正式 migration 建立。

## 分層原則

| 層級 | 驗證重點 | PostgreSQL / Redis |
|---|---|---|
| Unit | 單一 Service、schema 或 pure helper 的分支與規則 | 不使用；依賴以有 `spec` 的 mock 取代 |
| Service integration | Repository、SQL、loader 與 transaction 行為 | 使用真實測試 PostgreSQL；共用 harness 也管理測試 Redis lifecycle |
| Infrastructure integration | migration、transaction、listener 與資源安全護欄 | 依 marker 使用真實 PostgreSQL / Redis |
| API integration | HTTP contract、dependency guard、真實登入與持久化 | 使用真實測試 PostgreSQL；需要 auth/state 時使用測試 Redis |

不要在 API 測試重複驗證所有 Service 內部細節。API 測試應觀察 status、response envelope、公開欄位、授權結果，以及下一個 request 是否讀得到已提交的狀態。

## Alembic 的責任

整合與 API 測試應依賴 Alembic 建立 schema，但不是每個 test 都跑一次。

- Alembic 負責「資料庫結構基線」：table、constraint、index、extension 與 migration 順序。
- `tests/utility/factory.py` 負責「案例資料」：User、Module access、Note 等必要 arrange data。
- 測試 request 負責「被測行為資料」：例如透過 POST 建立 Note，再用 GET/PATCH/DELETE 驗證契約。
- Unit tests 不需要 Alembic 或資料庫。

`Base.metadata.create_all()` 無法證明既有環境能由 migration 正確升級，因此整合測試不再使用它建立 schema。

## Integration test 生命週期

```text
Make target 載入 .env.test
  -> 驗證 testing mode 與本機專用 PostgreSQL / Redis 測試資源
  -> 連線後再次確認 current_database()
  -> 取得 session-level PostgreSQL advisory lock
  -> 重建 public schema
  -> Alembic upgrade head + current check_heads
  -> 啟動一次真實 FastAPI lifespan
  -> 每個 test 建立一條 connection + outer transaction
     -> factory / 每個 request 使用獨立 AsyncSession
     -> application commit 只釋放 savepoint
     -> test 結束 rollback outer transaction
  -> 關閉 lifespan
  -> 釋放 advisory lock
```

這代表 production code 仍可執行真實 `commit()`；測試不需要扭曲 Service transaction contract。因 request session 綁定同一條外層 connection 並使用 `join_transaction_mode="create_savepoint"`，案例結束時仍可一次 rollback。

Redis 不支援相同的 SQL transaction 模型，因此每個 integration case 前後都會對已確認的專用 Redis DB 執行 `FLUSHDB`。

目前所有 integration cases 共用同一個 app/bootstrap baseline，所以即使 Service test 的 assertion 只針對 PostgreSQL，也會啟動 lifespan 並清理專用 Redis；這些檔案仍需標記 `redis`，讓執行需求保持透明。若未來 Redis lifecycle 成為速度或故障定位瓶頸，應先把 DB bootstrap 從 app lifespan 抽成獨立 fixture，再把 Redis cleanup 下移到 API／Redis portfolio，而不是以條件分支跳過清理。

### 真實並行測試的例外

共用 `transactional_session_factory` 無法製造雙連線鎖等待。需要驗證真實競爭時，案例沿用相同的資源安全檢查、advisory lock、Alembic、session 級 app lifespan 與每例 Redis 清理，但另以 `AsyncSessionLocal` 建立已提交前置資料，讓每個並行任務各用獨立 Session。這些寫入不在 per-test outer transaction 內，fixture／案例必須在 `finally` 明確清理，不能依賴共用 rollback。

已存在的範例是 `tests/integration/test_finance_concurrency_integration.py`、`test_chat_join_race_integration.py` 與 `test_notification_subscribe_race_integration.py`。Chat／Notification 以 `pg_blocking_pids` 確認鎖等待；Finance 使用獨立 Session 的並行任務驗證冪等、鎖順序與總額守恆，未強制每輪都發生阻塞。覆蓋界線見 known-design §59。

這是獨立連線案例的明確例外；一般使用共用 savepoint 的測試仍不得在 test body 直接 `session.commit()`。同一 `AsyncSession` 仍只能依序查詢，資料庫 portfolio 也仍不可用 pytest-xdist 共用同一測試庫。

## 外部副作用邊界

API integration 應保留真實 endpoint、Service、Repository、PostgreSQL 與 Redis；只在系統邊界替換不可控或會離開測試環境的副作用。

- 寄信：以具型別的 captured sender 覆寫 `ResendEmailSender`，驗證收件者與驗證連結，案例結束後還原 override。
- 檔案：保留真實圖片驗證與磁碟 I/O，但以 `tmp_path` 覆寫測試案例的 upload directory；同時重讀資料庫列與 public file response。
- Turnstile：由 `.env.test` 的 testing 設定關閉外部驗證，不在每個案例重複 mock。
- application Service／Repository：API 測試不覆寫；否則 HTTP 成功只證明 mock 可用，無法證明 wiring 與 transaction contract。

測試替身必須是每個案例獨立、可觀察且 teardown 可還原。不要把 `lambda: None` 當成共用萬用 override，因為它既不驗證副作用，也可能掩蓋 wiring 錯誤。

## 共用測試資源的限制

目前 PostgreSQL 與 Redis 都是專用測試資源，但公司與家用環境可使用不同的本機 port。安全策略如下：

- `MODE` 必須是 `testing`，PostgreSQL 與 Redis host 必須是 loopback；只有 `MODE=testing` 不足以允許破壞性清理。
- PostgreSQL database 名稱必須明確包含測試用途，例如 `testdb` 或 `global_test_db`；port 由 `.env.test` 決定。
- Redis 必須使用非預設 `6379` 的專用測試 port；實際 port 由 `.env.test` 決定。
- schema reset 前會驗證 PostgreSQL 實際回報的 database 名稱。
- advisory lock 讓兩個 pytest process 無法同時操作共用 database。
- Alembic worker 被取消時，主 coroutine 會等背景 thread 收斂後才釋放鎖。
- 目前不可用 pytest-xdist 平行跑 DB tests。

若未來需要平行化，應為每個 worker 配置獨立 database 與 Redis namespace/index，再將 worker identity 納入 allowlist；不能只移除 advisory lock。

## 單一 lifecycle 與命令邊界

所有 integration tests 都使用相同的 Alembic／transactional lifecycle，可以安全地在同一個 pytest process 執行：

- `make test-api`：API integration tests。
- `make test-integration`：API、Service 與 harness integration tests。
- `make test`：Unit 與全部 integration tests。
- `make test-only f=...`：單一檔案或 node id；目錄應使用上面的 portfolio target。
- `make typecheck`：完整檢查 `app` 與 `tests`，不依賴手動維護的測試檔 manifest。

`transactional` marker 是 fixture 安全契約，不是另一套 portfolio。任何會啟動 transactional fixture graph 的測試若漏標，會在 schema reset 前 fail closed。

## 新增整合測試步驟

1. 只讀 endpoint、docs、request/response schema 與原測試，先列出公開 contract。
2. 選擇 tier；API contract 才使用 `AsyncClient`，單一 Service 分支優先留在 unit test。
3. 加入 `transactional`、`integration`、`api`、`db`，以及實際需要的 `redis` marker。
4. 移除 `asyncio.run`、`create_schema/drop_schema`、sync `TestClient` 與無關 dependency override。
5. 由 generic factory 建立最小前置資料；不要在 test 直接 new ORM model。
6. 寫精確 error envelope、成功欄位、分頁與敏感欄位缺席斷言。
7. 寫入或 PATCH 後，用下一個 request 重讀，確認 persistence，而非只相信 write response。
8. 依序執行單檔 Make target、對應 portfolio target、Ruff 與 `make typecheck`。

## 可信度護欄

新 harness 另有 regression tests 固定以下行為：

- 不安全的 DB/Redis identity 會在任何清理前失敗。
- 第二個 process 無法取得同一 database 的 advisory lock。
- Alembic head 能建立所有 ORM metadata tables。
- request/factory commit 在 outer transaction 中對獨立 connection 不可見。
- test teardown 後 sentinel User 不會持久化。
- 不使用 `AsyncClient` 的 transactional Redis test 仍會自動清理。
- 漏掉 `transactional` marker 時，會在 schema reset 前 fail closed。
- schema setup、migration cancellation、unlock 與 body/cleanup 雙錯都保留可診斷的 typed error。

## 常用命令

```bash
make test-services
make test-only f=tests/integration/api/test_note_api_integration.py
make test-note-pilot
make typecheck
make test-integration
make test
```

日常開發先用單檔與對應 portfolio；跨 feature 或 harness 異動完成後再執行完整 integration 與全套測試。
