# PostgreSQL Alpine 文字裁切問題與遷移參考

> 狀態：保留問題紀錄與備案，暫不執行遷移。更新：2026-10-05。
> 維護者補充：問題曾在 dev 測試環境發生；正式環境截至本次整理未遇到，目前也未再次遇到。未來若重現，再以本文協助排查與評估。

## 當時遇到的問題

| 項目 | 原紀錄 |
|---|---|
| 環境 | 本機 `fatkai_api_dev_db`，`postgres:18-alpine`（Alpine／musl） |
| 觸發情境 | 對含大量複合 Unicode 序列（例如 ZWJ 組合 emoji）的筆記做 `left()`／`substring()` 文字裁切 |
| 受影響路徑 | `list_public_notes`／`search_notes` 產生筆記摘要 |
| 錯誤 | `asyncpg.exceptions.CharacterNotInRepertoireError`；裁切結果含無效 UTF-8 位元組 |
| 當時比較 | 同樣資料在 `postgres:18`（Debian／glibc）測試，各裁切長度正常 |
| 歷史重現資料 | 本機筆記 id 18、53；之後需以實際內容重現，不能假設其他環境的同 id 是相同資料 |

這些是當時開發環境的觀察，尚未在正式環境重現，也不表示所有 Alpine 版本都會出現相同行為；若再次發生，需核對實際 image、資料與查詢。

## 目前處理方式

[NoteRepository](../../app/features/note/repositories/note_repo.py) 已改為先以 `convert_to(..., "UTF8")` 取得 bytea，再按位元組裁切，最後由 Python 安全解碼並限制字元數；這是現有的繞過方式。

repo 的 [dev compose](../../deploy/docker/docker-compose.db.yml) 與 [正式部署 compose](../../deploy/docker/docker-compose-deploy.yml) 仍設定 `postgres:18-alpine`。保留本文件是為了未來遇到同類問題時有排查依據，不構成待修 finding 或自動遷移指令。

## 何時重新評估

- dev 或正式環境再次出現相同 UTF-8／筆記摘要錯誤。
- 有新增查詢使用文字裁切，且確認受到同類問題影響。
- 計畫更新 PostgreSQL image 時，需要重新確認相容性。

先保留錯誤類型、image tag／digest、PostgreSQL 版本、encoding／locale、查詢與可重現內容；在隔離環境比較 Alpine 與 Debian 映像，確認現有繞過方式是否仍有效，再決定修查詢或遷移。

## 必要時的遷移參考

候選方案是將 `postgres:18-alpine` 換為同 PostgreSQL 18 大版本的 `postgres:18`（Debian／glibc），使用新 volume 並透過邏輯備份還原資料。此方案尚未執行。

| 階段 | 應確認的事項 |
|---|---|
| 隔離演練 | 依[備份還原手冊](backup-and-restore.md)驗證 recovery set，還原到新空庫，比對筆數、筆記摘要與圖片；記錄新舊 encoding／locale |
| 準備 | 選定 image、建立新的 named volume；Postgres 18 掛載維持 `/var/lib/postgresql`；保留舊 container／volume 與原 compose 設定 |
| 切換 | 安排維護窗口、停止寫入、取得並驗證最新備份；固定 container name 需先讓舊容器讓路，再還原到新空庫 |
| 驗證 | 依還原手冊輪替 `SECRET_KEY`、執行 migration、確認 health／登入／圖片與舊 token 失效；額外測試原問題內容 |
| 回退 | 驗證失敗時停止服務，以保存的原設定與舊 DB／uploads 回退；驗證完成前保留所有回退資源 |
| 收尾 | 確認新環境穩定且排程備份正常，才逐一清理舊資源；同步 dev／正式部署設定並回填還原驗證紀錄 |

實際操作指令以當時的 compose 與備份還原手冊為準。backup image 使用 Debian 與 PostgreSQL 18 client，既有 recovery set 格式可供演練；可還原性仍需實際驗證。

## 已完成的 Postgres 18 volume 修正

2026-10-01 的 `M-027` 已將 dev／正式環境的 named volume 掛載改為 `/var/lib/postgresql`，並完成 DB 還原與容器重建後的資料保留驗證，詳見 [known-design §67](../decisions/known-design-decisions.md#67-postgres-18-volume-mount-path-migrated-to-the-official-layout-resolved-2026-10-01)。

該次處理的是資料持久化掛載；Alpine → Debian／glibc 切換仍是本文保留的未執行備案。
