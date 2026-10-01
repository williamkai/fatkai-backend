# PostgreSQL Alpine → glibc Image 遷移計畫

## 背景

正式站與本機開發皆使用 `postgres:18-alpine`(musl libc build)。已在本機 `fatkai_api_dev_db` 實測確認:此 build 的
`left()`/`substring()` 文字層字元裁切,對含大量複合 Unicode 序列(如 ZWJ 組合表情符號)的內容計算字元邊界有缺陷,會切出無效
UTF-8 位元組序列,導致 `list_public_notes`/`search_notes` 對特定筆記拋出
`asyncpg.exceptions.CharacterNotInRepertoireError`。用完全相同資料在官方 `postgres:18`(Debian/glibc)測試,所有裁切長度皆正常,證實是
Alpine/musl build 本身的缺陷,非應用層邏輯問題。應用層已改用 bytea 層級裁切繞開此缺陷(見
`app/features/note/repositories/note_repo.py`),但正式站資料庫本身仍是同一個有缺陷的 build,此文件規劃根本修復:把正式站
DB image 換成 glibc 版。

`deploy/docker/Dockerfile.backup` 本身已是 `debian:bookworm-slim` + `postgresql-client-18`,備份用的 `pg_dump` client
從一開始就是 glibc,與 DB server 的 libc 無關,因此既有備份格式與還原流程完全可以沿用,不需要另外設計。

## 目標與範圍

- `deploy/docker/docker-compose-deploy.yml` 的 `db.image`:`postgres:18-alpine` → `postgres:18`。同一個 PostgreSQL 18
  大版本,只換底層 OS/libc,不牽涉 `pg_upgrade`。
- 使用全新 volume,不重用舊的 data 目錄,避免 musl/glibc collation 混用造成索引不一致的風險。
- 走既有的邏輯備份/還原流程(`pg_dump` plain SQL → `psql` 灌回),即 `docs/operations/backup-and-restore.md` 已記載的還原契約。
- 全程保留舊 container 與舊 volume 到觀察期結束,做為比 `.sql.gz` 備援更快的即時 rollback 路徑。

## 已知限制與注意事項

- `docker-compose-deploy.yml` 的 `db` service 有寫死 `container_name: fatkai_api_db`,不能讓新舊兩個容器同名並存,遷移
  過程用 `docker rename` 讓舊容器暫時讓路,而不是刪除它。
- 新容器明確帶 `POSTGRES_INITDB_ARGS=--locale=en_US.UTF-8 --encoding=UTF8`,不依賴 image 預設值,確保與現有
  `en_US.utf8` collate/ctype 一致。
- 還原後依 `backup-and-restore.md` 規定必須輪替 `SECRET_KEY`,即使這次資料實際上沒有遺失,因為走的是完整還原路徑,舊
  token 必須全部失效。

## 第 0 步:遷移前的本機演練(建議,不動正式站)

用最新一份 `fatkai_db_<timestamp>.sql.gz` 在本機/隔離環境對全新 `postgres:18` 容器做一次完整還原,確認:

- 資料筆數與原始 dump 一致。
- 目前會觸發 `CharacterNotInRepertoireError` 的筆記(本機已知 id 18、53)可以正常被 `list_public_notes` 讀取,不再噴錯。

此演練同時是 `backup-and-restore.md`「Restore Drill」表格第一次真正執行的機會(目前該表寫「尚未執行」),完成後應回填該表。

## 第 1 步:準備(維護窗口開始前,可提前做)

1. 修改 `docker-compose-deploy.yml` 的 `db` service:

   ```yaml
   db:
     image: postgres:18
     environment:
       - POSTGRES_USER=${DATABASE__POSTGRES__USER}
       - POSTGRES_PASSWORD=${DATABASE__POSTGRES__PASSWORD}
       - POSTGRES_DB=${DATABASE__POSTGRES__DB_NAME}
       - POSTGRES_INITDB_ARGS=--locale=en_US.UTF-8 --encoding=UTF8
     volumes:
       - fatkai_api_pg_data_glibc:/var/lib/postgresql
   ```

   `volumes:` 區塊新增 `fatkai_api_pg_data_glibc:`,**先不要刪除**原本的 `fatkai_api_pg_data:`。

2. 確認最近一次排程備份成功:

   ```bash
   docker exec fatkai_api_backup cat /backup/last_success
   ```

   並照 `backup-and-restore.md`「部署後檢查」段落驗 checksum。

## 第 2 步:維護窗口執行(會短暫停機)

```bash
cd <production repo 路徑>

# 1. 停前端流量與 backend,db 先保留活著當比對基準
docker compose -f deploy/docker/docker-compose-deploy.yml stop backend nginx

# 2. 立刻手動備份,拿到停機當下最新資料,不要只信賴前一天 02:00 的排程備份
docker exec fatkai_api_backup /app/backup.sh
docker exec fatkai_api_backup cat /backup/last_success
# 記下這次印出的 timestamp

# 3. 照 backup-and-restore.md「還原前置作業」段落,驗證這批 recovery set 的 checksum

# 4. 舊 db container 讓路(container_name 寫死,不能兩個同名並存),但不動它的 volume
docker rename fatkai_api_db fatkai_api_db_old_alpine
docker stop fatkai_api_db_old_alpine

# 5. 套用第 1 步改好的 compose 設定,啟動全新的 glibc 版空白 db
docker compose -f deploy/docker/docker-compose-deploy.yml up -d db
docker compose -f deploy/docker/docker-compose-deploy.yml ps db   # 等 healthy

# 6. 把第 2 步拿到的 dump 灌進這顆全新空的 db(沿用既有還原指令)
docker exec fatkai_api_backup bash -lc '
  gzip -dc "/backup/fatkai_db_<timestamp>.sql.gz" |
  PGPASSWORD="$DATABASE__POSTGRES__PASSWORD" \
    psql -v ON_ERROR_STOP=1 -h db \
      -U "$DATABASE__POSTGRES__USER" \
      -d "$DATABASE__POSTGRES__DB_NAME"
'

# 7. 驗證:筆數比對(舊容器暫時啟動來比對,比對完再停回去)
docker start fatkai_api_db_old_alpine
docker exec fatkai_api_db_old_alpine psql -U <user> -d <db> -c "SELECT count(*) FROM notes;"
docker exec fatkai_api_db          psql -U <user> -d <db> -c "SELECT count(*) FROM notes;"
docker exec fatkai_api_db_old_alpine psql -U <user> -d <db> -c "SELECT id FROM notes WHERE visibility='public';"
docker stop fatkai_api_db_old_alpine

# 8. 依 backup-and-restore.md 規定,啟動 backend 前輪替 SECRET_KEY
#    (至少 32 字元全新隨機值,不寫入 repo/history/log)

# 9. 啟動 backend,確認 /health 正常後再開 nginx
docker compose -f deploy/docker/docker-compose-deploy.yml up -d backend
docker compose -f deploy/docker/docker-compose-deploy.yml up -d nginx
```

## 第 3 步:還原後驗證

照 `backup-and-restore.md`「還原後驗證」checklist 逐項確認(health、登入、Note/File 圖片流程、container log 無持續性錯誤、
還原前 Cookie 確實失效)。額外針對此次目標:直接呼叫 `list_public_notes` API,確認先前會 500 的筆記正常出現。

## Rollback(任何一步失敗都適用,不需要動用 `.sql` 備份)

```bash
docker compose -f deploy/docker/docker-compose-deploy.yml stop backend nginx db
docker rm fatkai_api_db
git checkout -- deploy/docker/docker-compose-deploy.yml
docker rename fatkai_api_db_old_alpine fatkai_api_db
docker compose -f deploy/docker/docker-compose-deploy.yml up -d db backend nginx
```

舊 container 與 volume 全程未被刪除,這條路徑比重新灌 `.sql.gz` 更快;既有備份流程仍是最後一道防線,未被取代。

## 第 4 步:收尾(觀察數天後)

- 確認新 db 之後至少跑過 1、2 次 02:00 排程備份都正常,再刪除 `fatkai_api_db_old_alpine` container 與舊 volume
  `fatkai_api_pg_data`。
- 回填 `docs/operations/backup-and-restore.md` 的「Restore Drill」表格(timestamp / 範圍 / 結果 / RTO)。
- 本機 `deploy/docker/docker-compose.db.yml` 同步換成 `postgres:18`,避免本機與正式站行為再分岔。

## 執行狀態

尚未執行。此文件僅為規劃,正式站尚未變更。

> **注意（M-027，已於 2026-10-01 處理）**：正式站與 dev 的 compose 已改掛載 `/var/lib/postgresql`（Postgres 18 官方 layout，資料實際在 `/var/lib/postgresql/18/docker`），本文範本也已同步。新 volume 掛載後是空庫，遷移一律用 `pg_dumpall` 備份後 restore，並以筆數核對；詳見 known-design-decisions §67。
