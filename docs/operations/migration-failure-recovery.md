# Migration 失敗復原 Runbook

`deploy/scripts/entrypoint.sh` 在每次 backend 容器啟動時先執行 `alembic -c deploy/alembic.ini upgrade head`，再啟動 uvicorn；腳本使用 `set -euo pipefail`，migration 失敗即結束。backend 設有 `restart: always`，因此失敗的 migration 會讓容器 crash loop，`deploy.sh` 的 `up -d --wait --wait-timeout 180` 逾時後印出 backend 最後 50 行日誌並以失敗結束（CI 部署 job 失敗）。

指令預設在**部署根目錄**（`/home/william/fatkai-api`）執行，compose 檔為 `deploy/docker/docker-compose-deploy.yml`。為簡化，先設定：

```bash
cd /home/william/fatkai-api
DC="docker compose --env-file .env -f deploy/docker/docker-compose-deploy.yml"
```

## 部署前預防

`deploy.sh` 在 `up -d --build`（會觸發新版 backend 自動 migrate）之前，已自動執行 `docker exec -u backupuser fatkai_api_backup /app/backup.sh`，部署 log 會出現「部署前備份」字樣。行為：

- 備份成功：繼續部署。
- 備份失敗（含備份容器存在但未執行、排程備份進行中取不到鎖）：**中止部署**，不啟動新版服務；修正原因（或等排程備份結束）後重新發版。
- 備份容器不存在（首次部署）：印出說明並略過，不影響部署。

部署後仍可手動確認成功標記（細節見 [backup-and-restore.md](backup-and-restore.md)）：

```bash
docker exec fatkai_api_backup cat /backup/last_success
```

此外先在 PR 檢視 `deploy/migrations/versions/` 新 revision 是否可 downgrade、是否含大表鎖定或長時間資料搬移。

## 1. 判斷是否為 migration 失敗

```bash
docker ps -a --filter name=fatkai_api_backend      # STATUS 反覆 Restarting 即 crash loop
docker logs --tail=100 fatkai_api_backend           # 找 "Running Alembic migrations" 之後的 traceback
```

- 日誌停在 `Running Alembic migrations...` 後出現 Alembic／SQLAlchemy 錯誤：migration 失敗，繼續本文件。
- 日誌已出現 `Starting Uvicorn...` 才崩潰：屬應用程式啟動錯誤，不是 migration 問題。

## 2. 暫停 crash loop

crash loop 會每次重試 migration 並持續占用資料庫連線／鎖，先停下：

```bash
$DC stop backend
```

`docker stop` 後 `restart: always` 不會自動重啟；之後 `deploy.sh` 或 `up -d` 才會再拉起。若 nginx 仍在對外，可一併 `$DC stop nginx`，避免回 502。

## 3. 查看資料庫目前 revision

backend 在 crash loop 中無法 `docker exec`，改用一次性容器覆寫 entrypoint（需 db 與 redis 在運作）：

```bash
$DC run --rm --no-deps --entrypoint alembic backend -c deploy/alembic.ini current
$DC run --rm --no-deps --entrypoint alembic backend -c deploy/alembic.ini history --verbose | head -40
```

PostgreSQL 的 DDL 多為交易式：單一 revision 中途失敗通常已整段 rollback，`current` 仍停在前一個 revision，此時**不需要 downgrade**。以下情況才需處理：

- revision 內有不可交易的操作（例如 `CREATE INDEX CONCURRENTLY`、`ALTER TYPE ... ADD VALUE`）或多個 revision 已部分套用：`current` 與實際 schema 可能不一致，先確認實際狀態再決定。
- 檢查 schema：`docker exec -it fatkai_api_db psql -U "$DATABASE__POSTGRES__USER" -d "$DATABASE__POSTGRES__DB_NAME"`（變數取自 `.env`），用 `\d <table>` 比對。

## 4. 復原選項（由輕到重）

### A. 修正 migration 後重新部署（優先）

migration 本身有誤且未套用：在 `dev` 修正 revision、發版重新部署即可。若容器仍在 crash loop，部署會拉新映像並重啟。

### B. 回滾映像到上一版

migration 尚未改動資料庫（`current` 仍是舊 revision）時，把 `backend` 映像換回上一個可用 tag 後 `$DC up -d --wait backend`。注意 compose 內為 `:latest`，需先在伺服器 `docker pull ghcr.io/williamkai/fatkai-api:<舊 tag>` 並暫時改 tag；操作完務必讓正式部署流程再把版本帶回。

### C. 手動 downgrade

僅在新 revision 已部分／完整套用，且舊程式碼需要舊 schema 時使用，前提是該 revision 的 `downgrade()` 已確認可逆且不會刪資料：

```bash
$DC run --rm --no-deps --entrypoint alembic backend -c deploy/alembic.ini downgrade -1
$DC run --rm --no-deps --entrypoint alembic backend -c deploy/alembic.ini current
```

`downgrade` 若會 DROP 欄位或表（資料遺失），先確認「部署前預防」的備份存在再執行。成功後依 B 把映像換回與 schema 相符的版本。

### D. 從備份還原

schema 或資料已損毀、downgrade 不可行時，依 [backup-and-restore.md](backup-and-restore.md) 的「還原前置作業」「完整還原」與「還原後驗證與 Rollback」執行；備份是還原到備份時點，之後的新資料會遺失，須在維護時段、由人工確認後進行。

## 5. 復原後驗證

```bash
$DC up -d --wait --wait-timeout 180 backend
docker logs --tail=50 fatkai_api_backend
$DC run --rm --no-deps --entrypoint alembic backend -c deploy/alembic.ini current   # 應為 head
curl -fsS http://127.0.0.1:8080/health
```

確認 nginx 已啟動（`$DC up -d nginx`）、主要登入與讀寫流程正常，並將事故與原因記錄到部署紀錄 `logs/deploy.log`。

## 注意

- 不要在 crash loop 期間反覆 `docker restart`；每次重啟都會再跑一次 migration。
- 應用程式連線有 `lock_timeout`（10 秒）與 `statement_timeout`（60 秒）；Alembic 使用自建 engine，只設 `lock_timeout`（30 秒，`deploy/migrations/env.py` 的 `_MIGRATION_LOCK_TIMEOUT_MS`），刻意不設 `statement_timeout`，資料型 migration 可能執行很久。

## lock_timeout 失敗

現象：deploy log／backend 日誌在 `Running Alembic migrations` 後出現 `lock timeout`（`canceling statement due to lock timeout`，`LockNotAvailableError`），migration 約 30 秒內失敗、容器 crash loop，`deploy.sh` 逾時失敗。代表 DDL 要取的鎖被其他連線占住（長交易、尚未結束的備份 `pg_dump`、卡住的連線）。

處理：交易式 DDL 已整段 rollback，通常不需 downgrade。先 `$DC stop backend` 停止 crash loop，用 `pg_stat_activity` 找出阻塞者並等其結束（備份約在台北時間 02:00 前後，避開該時段），確認 `current` 仍為舊 revision 後重新發版。
