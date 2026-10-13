# 發版前查核清單：Nathan 審查修正批（2026-10-13 決議）

這份是審查修正批（索引整理、`users.email` 約束、`file_resources.url` 唯一索引、註冊流程與聊天室協議變更）上線前的**資料庫查核與演練步驟**。
決議來源與各項範圍見 `docs/code-review/current.md`；備份還原流程見 `docs/operations/backup-and-restore.md`；發版標準流程見 `docs/agent-playbooks/release.md`。

查詢一律在「還原到本機 Dev 的正式備份」上執行，不要連正式區。

## 0. 先把正式備份還原到本機另一個資料庫

1. 依 `backup-and-restore.md` 的「還原前置作業」與「完整還原」，把最新備份還原到**本機新建的空資料庫**（例如 `fatkai_restore`），不要覆蓋日常使用的 Dev 資料庫。
2. 以下查詢用 `psql` 對該資料庫執行；`<db>`、`<user>` 換成你的設定：

   ```bash
   psql -h localhost -U <user> -d fatkai_restore
   ```

3. 備份是每晚一份，資料最多落後一天；這裡要確認的是「歷史遺留的重複或大寫」，落後一天不影響。**上線當天**部署前再用同一批查詢對正式區做唯讀複查一次（第 5 節）。

> 注意：`pg_stat_user_indexes` 的 `idx_scan` 等統計資訊**不在 pg_dump 內**，還原後是空的，無法用來判斷索引有沒有被用到。本批索引整理改以結構（欄位是否被其他索引覆蓋）判斷，不依賴 `idx_scan`。

## 1. S22：`file_resources.url` 唯一索引

要加唯一索引，現有資料必須沒有重複 url。

```sql
-- 1-1 重複的 url（預期 0 列）
SELECT url, count(*) AS cnt, array_agg(id ORDER BY id) AS ids
FROM file_resources
GROUP BY url
HAVING count(*) > 1;

-- 1-2 最長的 url 位元組數（btree 單列上限約 2.7 KB；預期遠小於 255，因為只存單一檔名）
SELECT max(octet_length(url)) AS max_url_bytes FROM file_resources;

-- 1-3 哪些資料表以外鍵參照 file_resources（若 1-1 有重複，要逐一查這些表誰在引用）
SELECT conrelid::regclass AS referencing_table, conname
FROM pg_constraint
WHERE contype = 'f' AND confrelid = 'file_resources'::regclass
ORDER BY 1;
```

**結果判讀**

| 結果 | 處理 |
|---|---|
| 1-1 為 0 列、1-2 小於 255 | 通過，可直接加唯一索引 |
| 1-1 有列 | **不要直接刪**。先用 1-3 列出的表查每個 id 被誰引用，決定保留哪一列、把引用改指向保留列，再刪多餘列；並確認磁碟上該檔案只被保留列使用。把處理方式告訴我，我會把清理步驟寫進遷移前置說明 |

## 2. S26：`users.email` 小寫約束

要加 `CHECK (email = lower(email))`，現有資料必須全是小寫。

```sql
-- 2-1 含大寫的 email（預期 0 列）
SELECT id, email FROM users WHERE email <> lower(email);

-- 2-2 轉小寫後會重複的 email（預期 0 列）
SELECT lower(email) AS normalized, count(*) AS cnt, array_agg(id ORDER BY id) AS ids
FROM users
GROUP BY lower(email)
HAVING count(*) > 1;
```

**結果判讀**

| 結果 | 處理 |
|---|---|
| 兩者皆 0 列 | 通過 |
| 2-1 有列、2-2 為 0 列 | 遷移會先 `UPDATE users SET email = lower(email)` 再加約束；先確認該使用者的登入與 Google 綁定不受影響 |
| 2-2 有列 | 兩個帳號 email 只差大小寫，需要人工決定合併或改信箱，**先停止這批遷移**並告訴我 |

## 3. S23：重複索引移除

本批只移除下列 6 個索引（皆已確認其欄位被另一個索引的最左前綴完整覆蓋，移除不影響查詢與外鍵動作）：

| 資料表 | 移除 | 由誰覆蓋 |
|---|---|---|
| `note_file_attachments` | `ix_note_file_attachments_file_resource_id` | `ix_note_file_attachment_file`（欄位完全相同） |
| `note_file_attachments` | `ix_note_file_attachments_note_id` | `ix_note_file_attachment_note_order (note_id, sort_order)` |
| `date_invites` | `ix_date_invites_host_user_id` | `ix_date_invites_host_created (host_user_id, created_at)` |
| `date_locations` | `ix_date_locations_host_user_id` | `ix_date_locations_host_created (host_user_id, created_at)` |
| `date_invite_guests` | `ix_date_invite_guests_invite_id` | `ix_date_invite_guests_invite_status (invite_id, status)` |
| `date_invite_locations` | `ix_date_invite_locations_invite_id` | `ix_date_invite_locations_invite_order (invite_id, sort_order)` |

```sql
-- 3-1 確認正式備份裡這 6 個索引與覆蓋它們的索引都存在（預期 12 列）
SELECT tablename, indexname
FROM pg_indexes
WHERE indexname IN (
  'ix_note_file_attachments_file_resource_id', 'ix_note_file_attachment_file',
  'ix_note_file_attachments_note_id',          'ix_note_file_attachment_note_order',
  'ix_date_invites_host_user_id',              'ix_date_invites_host_created',
  'ix_date_locations_host_user_id',            'ix_date_locations_host_created',
  'ix_date_invite_guests_invite_id',           'ix_date_invite_guests_invite_status',
  'ix_date_invite_locations_invite_id',        'ix_date_invite_locations_invite_order'
)
ORDER BY tablename, indexname;

-- 3-2 全庫「欄位完全相同」的重複索引（預期只有 note_file_attachments 那一組；多出來的請貼給我）
SELECT indrelid::regclass AS table_name,
       array_agg(indexrelid::regclass ORDER BY indexrelid) AS identical_indexes
FROM pg_index
GROUP BY indrelid, indkey, indclass, indoption,
         coalesce(indpred::text, ''), coalesce(indexprs::text, '')
HAVING count(*) > 1;
```

**結果判讀**：3-1 不是 12 列代表正式區索引名稱與 model 不一致，貼給我再調整遷移（遷移本身用 `DROP INDEX IF EXISTS`，不會因為不存在而失敗）。

另外掃描 model 發現約 25 個其他「被複合索引最左前綴覆蓋」的單欄索引（財務、訓練、聊天室等），屬同一類，併入 S24 的索引盤點，記在 `docs/code-review/optimization-backlog.md`，本批不處理。

## 4. 遷移演練與驗證

等實作完成並產出遷移檔後：

1. 在還原的資料庫上執行 `make db-up`（對準 `fatkai_restore`，確認 `.env` 的資料庫名稱），確認新遷移全部成功。
2. 重跑第 1～3 節的查詢，預期：
   - `file_resources` 出現唯一索引（`\d file_resources`）。
   - `users` 出現 `CHECK (email = lower(email))`（`\d users`）。
   - 3-1 的 6 個被移除的索引不再存在、6 個覆蓋索引仍在。
3. 手動驗證：用大寫 email 嘗試 `INSERT INTO users ...`（或 `UPDATE users SET email = upper(email) WHERE id = ...`）應被約束擋下。
4. 演練完成後把 `fatkai_restore` 清掉或重還原。

## 5. 上線當天（部署前，對正式區做唯讀複查）

只跑 1-1、2-1、2-2 三個查詢（皆為 `SELECT`，不改資料），預期都是 0 列。與備份當時相比，這段時間若新增了重複或大寫資料，這裡會抓到。

## 6. 其他上線檢查

| 項目 | 檢查 |
|---|---|
| 資料庫遷移 | 部署流程會自動執行；確認含 `a7d3e91c5b24`（workout_sessions 複合索引）與本批新遷移 |
| 部署設定（S21） | `docker compose up` 後 `db`、`redis`、`backend`、`backup` 皆 healthy；`docker exec fatkai_api_backup env` 不應出現 `JWT`、`RESEND`、OAuth 相關變數 |
| backup 映像（N17） | 重新 build `Dockerfile.backup` 成功（指紋比對通過）；`docker exec fatkai_api_backup /app/backup.sh` 手動跑一次成功 |
| nginx（N15） | `nginx -t` 通過並 reload；聊天室 WebSocket 能連線 |
| 前後端協議（S3、S36、S17） | 這三項變更前後端必須**同時部署**。部署瞬間 Redis 內舊格式的待驗證註冊資料（含 `password_hash`）不遷移：使用者點舊連結後改為設定密碼即可，多餘欄位會被忽略，最多 24 小時後全部過期 |
| 驗證 token | 註冊 → 收信 → 點連結 → 設定密碼 → 登入，完整跑一次 |
| 聊天室（S17、S36） | 建立私人房間密碼少於 8 字應被拒絕；連續輸入錯誤密碼 5 次後被鎖（close code 4003）；送出訊息被限流時輸入框內容會還原 |
