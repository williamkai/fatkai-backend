# 專案圖譜索引

所有圖都用 Mermaid 撰寫，GitHub 與多數 Markdown 預覽器可直接渲染。

| 層級 | 內容 | 產生方式 | 狀態 |
|---|---|---|---|
| 0 | [系統全貌](./00-system-context.md)：脈絡圖、容器圖、啟動順序 | 手畫，依實際部署與設定檔 | 完成 |
| 1 | [程式分層與依賴規則](./01-layered-architecture.md)：分層、Feature 邊界、DI 組裝、交易 | 手畫，依 `AGENTS.md` 與實際目錄 | 完成 |
| 2 | [資料模型 ER 圖](./er/README.md)：依 feature 切分 | 自動產生：`make diagrams-er` | 完成 |
| 3 | [依賴關係圖與規則檢查](./dependencies/README.md)：分層依賴、feature 依賴、規則違規清單 | 自動產生：`make diagrams-deps` | 完成 |
| 4 | 各功能流程（序列圖、狀態圖）：[auth](./features/auth.md)、[chat](./features/chat.md)、[date_invite](./features/date_invite.md)、[file](./features/file.md)、[finance](./features/finance.md)、[fitness](./features/fitness.md)、[health](./features/health.md)、[image_transform](./features/image_transform.md)、[life_calculator](./features/life_calculator.md)、[note](./features/note.md)、[notification](./features/notification.md)、[nutrition](./features/nutrition.md)、[user](./features/user.md) | 手畫，逐 feature 讀程式碼；每份文末有「觀察」與「待確認」 | 完成（13/13） |
| 5 | [橫切關注點總覽](./05-cross-cutting.md)：認證撤銷、授權、限流、例外處理、Fail-closed 對照、即時推播、圖片轉換、離線同步、日誌監控 | 手畫，依實際程式碼 | 完成 |

## 維護原則

- 自動產生的檔案開頭有註解標示，**不要手改**，請重跑指令。
- 手畫的圖每份開頭都列出來源檔案；程式碼大改時，回頭對照來源檔案更新。
- 圖只回答「長什麼樣」；「為什麼這樣設計」請看 `docs/adr/`。
