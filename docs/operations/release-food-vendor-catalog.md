# 發版操作清單：食物廠商／分類／過敏原與全家匯入

這份是這一版（食物庫新增廠商、分類、過敏原、咖啡因，並匯入全家 2,089 筆商品）的一次性操作順序。
版本號與 tag 的標準流程見 `docs/agent-playbooks/release.md`，備份還原見 `docs/operations/backup-and-restore.md`，決策見 ADR-0012。

2026-10-16 維護核對：目前程式已包含後續 v0.34.0 遷移，以下保留食物目錄首次發版／首次匯入的操作順序，不表示仍須重新發版。本輪未連線正式區；既有資料連結核對與 PWA 真機驗收仍見 [目前審查紀錄](../code-review/current.md)。匯入檔共 2,089 筆，其中 21 筆指定連結既有食物；實際新增／更新／略過數以目標資料庫試跑結果為準。

## 這一版會發生什麼

| 項目 | 說明 |
|---|---|
| 資料庫遷移 | `c174a2a75760`（部署時自動執行）：新增廠商、分類、廠商關聯三張表與食物新欄位；舊 `brand` 是通路名稱（全家等）的食物改成廠商關聯並清空 `brand` |
| 後端 API | 新增廠商／分類端點、食物搜尋篩選與欄位、`/v1/options` 的 `nutrition`、Admin 匯入端點 |
| 前端 | 食物庫串接、PWA 離線同步（Dexie v6）、Admin 廠商／分類管理與匯入頁面 |
| 資料匯入 | 發版後由 Admin 在匯入頁面分 5 次匯入，**不是**部署自動做的 |

## 首次發版前

1. **確認品質門檻**：後端 `make lint`、`make typecheck`、`make test` 全綠；前端 `npm run type-check`、`npx eslint src`、`npx vitest run`、`npm run build-only` 全綠。
2. **遷移演練（ADR-0012 要求）**：
   1. 手動做一次正式區備份（`docker exec -u backupuser fatkai_api_backup /app/backup.sh`），依 `backup-and-restore.md` 把最新備份還原到**本機 Dev 資料庫**（不要動正式區）。
   2. 記下還原後、遷移前的數字（見下方「核對 SQL」的「遷移前」）。
   3. `make db-up` 套用遷移。若失敗，多半是兩個公開食物只差「全家／7-11」這類通路品牌，清空品牌後撞到名稱唯一索引；先在 Dev 手動處理再重跑，並把處理方式記下來，正式區要照做。
   4. 執行「核對 SQL」的「遷移後」，數字應符合預期。
3. **匯入演練**：用還原後的 Dev 啟動後端與前端，Admin 登入後依「匯入」章節的流程對 5 個檔各**試跑**一次（先不要正式匯入）。首次匯入預期：5 檔合計 `created` 約 2068、`linked` 21、`failed` 0。先核對 `rules/links.csv` 的 21 個 id 與商品身分，再依是否曾匯入判讀 `linked`／`updated`／`skipped`；有失敗或身分不符時**不要往下做**（見「出問題時」）。
4. 通過後可以把 Dev 資料清掉重還原，保持乾淨。

## 發版當天

順序固定：**備份 → 後端（含遷移）→ 驗證 → 前端 → 匯入 → 驗證**。

### 1. 備份

```bash
docker exec -u backupuser fatkai_api_backup /app/backup.sh
docker exec fatkai_api_backup cat /backup/last_success
```

確認 `last_success` 是剛剛的時間，才往下做。

### 2. 發後端

照 `release.md` 的 1️⃣～6️⃣：squash `dev`、升版號、`uv lock`、品質門檻、單一發版 commit、先 push `main` 再 push tag。tag 一推就是上正式區，無法本地撤回。

發版訊息請註明：「須先於前端上線」、「含資料庫遷移（自動執行）」。

### 3. 驗證後端

- GitHub Actions 的 deploy job 成功（失敗則 back-merge 不會執行）。
- 在伺服器上確認遷移已包含 `c174a2a75760`（首次發版時的 head；後續版本應對齊該版 Alembic head），並跑「核對 SQL」的「遷移後」。
- 用瀏覽器或 curl 確認 `/v1/options/` 回應內有 `nutrition`；Admin 登入後 `GET /v1/admin/food-vendors/` 有 8 個廠商。

### 4. 發前端

照前端的 `docs/agent-playbooks/release.md`。**後端驗證通過後才發。**
升級後第一次開啟的 PWA 裝置，食物鏡像會被清空並重新同步，需要連線一次；發版說明請提醒使用者「升級後先連線打開一次」。

### 5. 匯入（Admin 在前端匯入頁面操作）

檔案在 repo 的 `scripts/family_mart/import/`，**依序**處理：

| 順序 | 檔名 | 筆數 |
|---|---|---:|
| 1 | `family-import-001.json` | 500 |
| 2 | `family-import-002.json` | 500 |
| 3 | `family-import-003.json` | 500 |
| 4 | `family-import-004.json` | 500 |
| 5 | `family-import-005.json` | 89 |

每個檔：

1. 選檔，保持預設選項（更新、含人工編輯過的、更新 Fork、補品牌，皆為勾選）。
2. 按**試跑**，確認 `failed` 是 0，數字合理。
3. 按**正式匯入**，確認視窗列出的選項沒問題後確認。
4. 看結果數字，再換下一個檔。

首次匯入的 5 個檔合計預期：`created` 約 2068、`linked` 21、`failed` 0。`forks_updated` 以正式區資料為準。API 是全有或全無，失敗的那檔不會寫入，可以修正後重送；重複匯入同一個檔時，依更新選項與現況回報 `updated` 或 `skipped`，不會重複建立。

> 沒有前端匯入頁面可用時（例如前端還沒上），改用 Postman：`POST /v1/admin/food-items/import`，body 為檔案內容再加 `{"dry_run": true, "on_existing": "update", "include_edited": true, "update_forks": true, "update_brand": true}`，確認後把 `dry_run` 改 `false`。需帶 Admin 的 `access_token` Cookie。

### 6. 匯入後驗證

跑「核對 SQL」的「匯入後」，並在前端確認：

- 食物庫搜尋「全家」有結果，卡片顯示來源與分類。
- 用一個**一般使用者**把一筆匯入的全家食物記進飲食紀錄（會建立該使用者的 Fork），成功即可。這一步專門驗證 Fork 複製廠商關聯沒有被商品代碼唯一索引擋下。
- 既有飲食紀錄筆數沒有變動。

## 核對 SQL

在資料庫容器內執行（`docker exec <db 容器> psql -U <user> -d <db>`）。

```sql
-- 遷移前（在套用遷移之前記下；舊 brand 是通路的食物與總量）
select count(*) filter (where parent_id is null and is_public and deleted_at is null) as public_roots,
       count(*) filter (where parent_id is not null and deleted_at is null) as forks,
       count(*) filter (where lower(brand) in ('全家','7-11','萊爾富','ok超商','全聯','costco','麥當勞','四海遊龍')) as channel_brand_foods
from food_items;
select count(*) as diet_logs from diet_logs where deleted_at is null;

-- 遷移後：廠商 8、分類 14；原本 brand 是通路的食物數 = 廠商關聯數；這些食物的 brand 已清空
select (select count(*) from food_vendors) as vendors,
       (select count(*) from food_categories) as categories,
       (select count(*) from food_vendor_items) as vendor_links,
       (select count(*) from food_items where lower(brand) in ('全家','7-11','萊爾富','ok超商','全聯','costco','麥當勞','四海遊龍')) as remaining_channel_brands;
select count(*) as diet_logs from diet_logs where deleted_at is null;   -- 應與遷移前相同

-- 首次匯入後：有商品代碼的全家關聯 = 2089（含連結的 21 筆）；公開食物增加約 2068
select count(*) as coded_links
from food_vendor_items i join food_vendors v on v.id = i.vendor_id
where v.code = 'family_mart' and i.vendor_product_code is not null;
select count(*) filter (where parent_id is null and is_public and deleted_at is null) as public_roots from food_items;
select count(*) as diet_logs from diet_logs where deleted_at is null;   -- 仍與遷移前相同
```

## 出問題時

| 狀況 | 處理 |
|---|---|
| 遷移失敗（部署失敗） | 資料庫維持舊版本（遷移在交易內回滾）；但 `deploy.sh` 是先換上新版 backend 容器，容器啟動時 entrypoint 才執行 Alembic，因此新容器會 crash loop（反覆重啟），不會停留在舊版。依 `migration-failure-recovery.md` 的 runbook 先 `stop backend` 止住 crash loop，再修正 migration 後重新發版、回滾映像或用發版前備份還原 |
| 首次試跑的 `linked` 不是 21，或目標身分不符 | 不要正式匯入。先確認是否曾匯入（已存在的關聯可能計入 `updated`／`skipped`），再重新匯出正式區的食物與 id，對照 `scripts/family_mart/rules/links.csv` 修正後執行 `make family-build`，commit 規則與新的 `import/` 再匯入 |
| 試跑 `failed` > 0 | 看逐筆原因：多半是名稱＋品牌與既有食物撞名（用 `rules/links.csv` 連結或 `rules/renames.csv` 改名）；改完 `make family-build` |
| 某一批正式匯入失敗 | 全有或全無，該批沒有寫入；照原因處理後重送同一個檔即可 |
| 匯入後發現資料有誤 | 修 `rules/` 或 `source/`，`make family-build`，重新匯入（`on_existing=update` 會更新既有資料，不會重複建立） |
| 需要整個回復 | 用發版前的備份還原（`backup-and-restore.md`）；遷移 `downgrade` 也可回到舊結構，但會丟掉廠商、分類與過敏原資料 |

## 發版後待辦

- 前端：有真實 v5 PWA 的裝置實測升級（前端已記為殘餘風險）。
- 第一次停用廠商前，先處理 known-design §81（通路篩選線上與離線對已停用廠商的差異）。
- 做「排除過敏原」推薦前，回頭評估 known-design §80（公開食物過敏原可被任何使用者編輯）。
