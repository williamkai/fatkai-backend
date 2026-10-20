# Fatkai API 專案評價

> **歷史評價，非待辦清單（2026-10-02 對齊）**：本文件保留 2026-09-22 的評價與分數，現況見 [current.md](code-review/current.md)。已確認缺陷均已修復或決議；備份已記錄還原，RTO 已決議不設目標、不排程計時演練，見 [Recovery Contract](operations/backup-and-restore.md#recovery-contract)。下方舊建議不自動成為新的續審或實作任務。

評價日期：2026-09-22  
評價版本：`dev`／`c0e6c43`，`pyproject.toml` 版本為 `0.25.0`  
評價背景：個人開發、自學練習、實際自用，架構隨需求逐步演進。

## 我對這個專案的整體看法

**這是一個已經有工程深度、值得繼續經營的個人後端專案。從實作看，你的練習已經涵蓋「讓功能成立」之外的資料一致性、權限邊界、失敗處理與長期維護。**

最有價值的地方，是需求來自你自己的生活，而且需求有推動你思考資料的意義。例如公共 FoodItem 修改後，過去的 DietLog 應不應該改變；Account 分成子帳戶後，總資產要怎麼避免重複計算；權限被撤銷後，尚未到期的 token 要怎麼處理。這些問題在程式裡都有對應設計，並且有部分相當具體的測試保護。

以你的目標來看，這個專案的方向是好的，現有 Feature-Oriented Architecture 也有合理的用途。**我會建議你繼續沿用它，接下來把更多練習放在完整生命週期、實際還原與降低修改成本。**

目前的弱點是各功能的成熟度不完全一致：較成熟的 Finance、auth、Note 有跨層測試，新加入的 date_invite 則主要靠單元測試；程式與文件的更新速度也開始出現落差。這代表專案走到了需要管理「持續演進成本」的階段。

這份評價針對目前可見的作品。它可以指出你已展現哪些工程能力，但無法單憑 repository 推算你的年資、職級，或認證正式環境在任何情境下都可靠。

> **後續更新（2026-10-01）**：本評價是 2026-09-22 的快照，原意見不改寫。其後的進展：已完成一次全專案審查（2026-10-01，來源報告由 Git 歷史查閱）並修復其中的 Critical（留言 WebSocket 佔連線池）與 11 項 Suggestion／8 項 Nit 中可直接處理者，其餘有明確決議（`known-design-decisions.md` §48、§64～§69）；備份還原已做過一次本機隔離演練並記入 `docs/operations/backup-and-restore.md`（RTO 已決議不設目標，不排程計時的 production-equivalent 演練）；發版保障維持「維護者本機手動 gate」，並把 Worker 型別檢查（`make typecheck-workers`）納入該 gate（§48），不加 CI job。

## 本次最需要先處理的具體問題

> **後續更新（2026-09-22，同日稍晚）：M-EVAL-01 已修復並以真實 PostgreSQL API integration 測試驗證，Medium 閘門限制已解除。**本節保留當時的原始評價敘述作為紀錄；現況與修復內容見 [目前待處理的審查紀錄](code-review/current.md)。

**M-EVAL-01／Medium：刪除約會邀請後，既有訪客 token 沒有跟著失效。**

OpenAPI 明確寫了「刪除後，所有受邀者的邀請連結一律失效」，但目前刪除只設定主表的 `deleted_at`；訪客查詢仍直接依 token 找 guest，沒有排除已刪除的父邀請。訪客 Service 也沒有補上這道檢查，因此原 token 持有者仍能讀取內容，並在原狀態與期限允許時回覆。

證據：[刪除契約：invites.py:158](../app/api/v1/docs/date_invite/invites.py#L158)、[刪除實作：date_invite_service.py:177](../app/features/date_invite/services/date_invite_service.py#L177)、[訪客查詢：date_invite_guest_repo.py:13](../app/features/date_invite/repositories/date_invite_guest_repo.py#L13)、[訪客驗證入口：date_invite_guest_service.py:114](../app/features/date_invite/services/date_invite_guest_service.py#L114)。

這是沿原始碼與文件確認的契約落差，**本次沒有新增 HTTP 重現測試，也沒有修改應用程式**。完整影響、重現步驟及修復驗證計畫已記入 [目前待處理的審查紀錄](code-review/current.md)。這不代表陌生人可以猜到 token；問題在於 host 刪除邀請後，先前已發出去的存取能力沒有被撤銷。

這個例子也說明接下來最值得練習的方向：一個功能的 create、update、delete 都各自能跑，仍然需要驗證「刪除後，其他入口是否真的一起停止運作」。

## 我實際看了什麼、驗證了什麼

本次做了全樹盤點與靜態掃描，閱讀領域文件、7 份 ADR、已知取捨、各 feature 的代表性實作，以及部分測試、部署和備份流程。這是整體作品評價加上風險抽查，沒有逐行審查全部程式。

| 項目 | 本次盤點結果 | 如何解讀 |
|---|---:|---|
| 業務與基礎設施 feature | 12 個 | 功能面已相當廣 |
| `app/` Python 檔案 | 441 個、34,253 行 | 包含空行、註解與 `__init__.py`，不是複雜度分數 |
| HTTP／WebSocket handler | 181 個 | 依 endpoint AST decorator 計數，不等同操作全數人工驗收 |
| 測試 Python 檔案 | 168 個、35,178 行 | 已有持續維護測試的規模 |
| 測試函式 | 1,290 個 | 參數化展開後，本次實際執行 1,550 個案例 |
| Alembic migration | 43 個 | 有明確的 schema 演進歷程 |

各功能的抽查重點如下；同一列內的成熟度判斷只涵蓋已讀路徑。

| 範圍 | 本次閱讀重點 | 評價 |
|---|---|---|
| `auth`／`user` | Cookie、token 撤銷與輪替、permission epoch、管理權限協調 | 已考慮權限變更後的行為與 Redis 失敗，不只完成登入 |
| `nutrition` | DietLog 寫入、Snapshot、份數重算、Decimal | 有清楚的歷史資料觀念 |
| `fitness` | Workout Session 與 sets 的整體寫入、Fork、冪等重送 | 有把一場 Workout 視為完整操作單位 |
| `health` | Body Metric 建立、同日衝突、profile context、Use Case | 跨 feature 資料需求有透過協調層處理 |
| `finance` | Transaction、餘額更新、Account 鎖定、partition、API 測試 | 本次最能展示資料一致性思考的部分 |
| `note` | 私人存取、公開審核、附件同步、生命週期測試 | 功能、權限與檔案引用已有整合考量 |
| `file` | 串流落檔、型別判定、commit 失敗與取消補償 | 失敗情境處理有深度 |
| `chat` | WebSocket 驗證、限流、Redis Pub/Sub 與重連 | 有理解多 worker 的即時通訊問題；仍有已接受的延遲取捨 |
| `notification` | 多裝置派送、timeout、失效訂閱清理 | 有把外部 HTTP 併發與共用 DB session 分開 |
| `life_calculator` | LifeGoal 的 owner 驗證、冪等建立、量化欄位預設 | 大致沿用既有模式，新增功能有一致的骨架 |
| `date_invite` | host／guest 入口、回覆、定案、刪除及 mock 測試 | 狀態設計有內容，但跨入口生命週期驗證不足 |
| 跨 feature 與維運 | Insights、共用 Repository、測試 harness、部署、備份 | 基礎完整；計算模組大小與恢復實證值得下一步投入 |

本次重新執行的結果：

| 命令 | 結果 |
|---|---|
| `uv run ruff check .` | 通過，未使用自動修正 |
| `make typecheck` | 0 errors、0 warnings |
| `make test` | **1,550 passed，3 warnings，121.24 秒** |

測試第一次因沙箱無法存取 uv 快取而未啟動，取得執行權限後完成上述測試。3 個 warnings 是 Starlette TestClient／HTTPX 與 Redis `setex` 的棄用提示，不是測試失敗。本次沒有跑 coverage，因此不宣稱覆蓋率百分比。

## 做得好的地方，以及為什麼有價值

### 1. 有從使用情境推導資料模型

FoodItem 的 Fork 與 DietLog 的 Snapshot，是這個專案很好的設計案例。公共資料會更新，個人歷史又需要穩定，兩者的責任不同。你沒有只靠前端記住當時的值，而是在資料模型與寫入路徑裡處理。DietLog 寫入時保存名稱、品牌、單位及計算值，這讓歷史資料的意義更清楚。

證據：[ADR-0002](adr/0002-fork-on-log-diet-food-snapshot.md)、[diet_log_service.py:225](../app/features/nutrition/services/diet_log_service.py#L225)。

Finance 也一樣。父 Account 自己的餘額、子 Account 的餘額與 `family_balance` 有明確區別，partition 透過 Transfer 分配資金；建立子帳與撥款由同一個 Use Case 提交。這是需求推動的結構，因為你真的需要避免分帳後算錯總額。

證據：[ADR-0005](adr/0005-finance-account-hierarchy.md)、[partition_finance_account_use_case.py:32](../app/features/finance/use_cases/partition_finance_account_use_case.py#L32)、[對應 API 驗證：test_finance_accounts_api_integration.py:565](../tests/integration/api/test_finance_accounts_api_integration.py#L565)。

這些設計能展示的能力是：**你開始在定義「什麼狀態才算正確」，並讓程式維持它。**

### 2. 分層有落到真正的責任邊界

抽查的 Endpoint 大多很薄，主要處理輸入、登入者與回應包裝；業務流程在 Service／Use Case；SQL 在 Repository。Finance 的 Transaction endpoint 就是清楚的例子。[transactions.py:41](../app/api/v1/endpoints/finance/transactions.py#L41)

Body Metric 需要 User 的 profile，但由跨 feature 的 Use Case 轉成 `BodyMetricProfileContext` 再交給 health。這讓 health 的 Service 可以專注處理自己需要的資料，而不用自己去理解 User 的整個 ORM graph。[body_metric_use_case.py:29](../app/use_cases/health/body_metric_use_case.py#L29)

全樹靜態掃描沒有發現 Repository 直接呼叫 `commit()`、Endpoint 直接匯入 provider 內部，或被掃到的業務 Service 互相跨 feature 注入。這不能證明所有路徑都完全正確，但表示規則已有相當程度的一致性。

對一人開發、涵蓋多種生活功能的專案，目前這種有 feature 邊界的單體結構是合理的。現有資料庫交易與部署流程都能集中處理，功能又有各自的歸屬。

### 3. 有處理「成功一次」之外的情況

Finance 建立 Transaction 時會先查 `client_uuid`，重送時回傳既有結果；撞到唯一性競態後也會重新查詢，避免再次套用餘額異動。帳戶則按固定 ID 順序鎖定，避免轉帳方向決定鎖順序。這些細節對保存正確的金額有實際意義。

證據：[finance_transaction_service.py:160](../app/features/finance/services/finance_transaction_service.py#L160)、[finance_account_repo.py:124](../app/features/finance/repositories/finance_account_repo.py#L124)。本次確認了實作意圖與相關測試，沒有另外做真實多連線壓力驗證。

File 上傳也值得肯定。流程包括型別判定、分塊寫入、暫存檔完成後替換，以及資料庫寫入失敗時補償清理。連 commit 被取消但實際已成功的情況，也有獨立確認資料後決定是否保留檔案的分支。

證據：[file_service.py:102](../app/features/file/services/file_service.py#L102)、[file_service.py:280](../app/features/file/services/file_service.py#L280)、[取消但已落地的測試：test_file_service.py:397](../tests/services/test_file_service.py#L397)。這一段測試會 mock 獨立資料庫確認結果，因此不能當作實際斷線演練的證明。

### 4. 測試有保護行為，不只確認呼叫成功

我特別看了 assertions，而不只看檔案數量。幾個好的例子：

- Account 已封存後修改歷史 Transfer，除了確認回 409，還會確認 Transaction 金額與另一端餘額沒有被改壞。[test_finance_accounts_api_integration.py:197](../tests/integration/api/test_finance_accounts_api_integration.py#L197)
- partition 超額時，確認沒有留下子 Account，接著重試同名建立，驗證失敗沒有殘留副作用。[test_finance_accounts_api_integration.py:588](../tests/integration/api/test_finance_accounts_api_integration.py#L588)
- admin 走一般 Note API，仍然不能讀取、公開或刪除別人的私人 Note。[test_note_api_integration.py:76](../tests/integration/api/test_note_api_integration.py#L76)
- 登入流程涵蓋註冊、驗證、登入、refresh、logout，並確認登出後舊 access token 被拒絕。[test_auth_api_integration.py:83](../tests/integration/api/test_auth_api_integration.py#L83)

整合測試也用真正的 Alembic migration 建立 schema，並透過 outer transaction／savepoint 隔離案例；執行破壞性清理前，先驗證資源是專用測試環境。這比「有很多 mock 測試」提供更多跨層保障。

證據：[tests/integration/conftest.py:43](../tests/integration/conftest.py#L43)、[integration_database.py:37](../tests/support/integration_database.py#L37)、[integration_resources.py:45](../tests/support/integration_resources.py#L45)。

### 5. 你有留下取捨的理由

ADR 和 known-design 裡有說明選擇原因、適用規模與重新評估條件。例如 Public catalog 的 Wiki 編輯不做完整版本歷史、Finance 暫時只支援 TWD，以及某些低頻維運操作保留較直接的實作。

這對個人專案尤其有幫助：幾個月後回來看，不需要只靠記憶猜「以前為什麼這樣寫」。你也能分辨哪些是刻意簡化，哪些才是尚未解決的問題。

證據：[ADR-0003](adr/0003-public-food-wiki-edit-no-version-history.md)、[known-design §22 與 §32](decisions/known-design-decisions.md)。其中 §32 接受的是容量取捨，並不接受越權、資料遺失或錯誤帳務，這個界線很合理。

## 我認為目前最值得改善的地方

### 1. 新功能需要跟上既有的跨層保障

`date_invite` 有不少 Service／Use Case／Schema 單元測試，但本次搜尋 `tests/integration/`，沒有找到該 feature 的測試。刪除測試確認的是 mock 的 `soft_delete` 與 `commit` 呼叫；它沒有接著從訪客入口驗證連結真的失效。[test_date_invite_service.py:504](../tests/services/test_date_invite_service.py#L504)

所以我會把下一個測試練習集中在一條完整流程：host 建立邀請 → guest 回覆 → host 定案或刪除 → guest 再操作。沿途驗證權限、持久化結果與拒絕後狀態。對日期邊界則讓資料真的進出 PostgreSQL，避免只用記憶體物件就認定時區行為正確。

**1,550 個案例全部通過是好訊號；是否涵蓋關鍵的失敗路徑，仍然需要個別確認。**

### 2. Insights 的修改成本值得開始管理

`app/use_cases/insights/get_energy_balance_insights.py` 已有 1,326 行。裡面同時包含資料讀取、日期區間、LOCF、逐日資料、體重推估、目標進度與 verdict。這些責任的變動原因並不完全相同。

不過，這個檔案已經有明確的中介 dataclass、短的 `execute()`，以及許多獨立計算函式，因此不是看到行數就需要推倒。較合適的時機是下一次修改其中一個計算區塊時，順便把該區塊移到 `app/use_cases/insights/` 內有清楚用途的模組，保留原本 API 與測試行為。

證據：[協調入口：get_energy_balance_insights.py:178](../app/use_cases/insights/get_energy_balance_insights.py#L178)、[推估函式：同檔案:918](../app/use_cases/insights/get_energy_balance_insights.py#L918)、[verdict：同檔案:1234](../app/use_cases/insights/get_energy_balance_insights.py#L1234)。

評估整理有沒有成功，可以看「改一個推估規則，需要同時理解多少無關內容」。檔案變短只是附帶結果。

### 3. 文件很多，現在要開始重視同步成本

README 的目錄與能力表仍集中在較早的功能，沒有完整呈現 chat、notification、life_calculator、date_invite；`CONTEXT.md` 也還沒有 notification、life_calculator、date_invite 的專節。[README.md:35](../README.md#L35)、[CONTEXT.md](../CONTEXT.md)

更具體的落差是 known-design §50 還把 admin 下架公開 Note 寫成未規劃實作，但目前 Service 已經有這項功能，既有審查紀錄也記載它已發版。這反映文件會隨演進變成過時資訊。[known-design §50](decisions/known-design/notes-and-date-invites.md#50-editing-an-already-approved-public-note-does-not-re-trigger-review-be-q01-accepted)、[note_service.py:147](../app/features/note/services/note_service.py#L147)

建議新增 feature 或改變既有決策時，同時檢查 README 能力表、Domain Language 與相關 known-design 條目。維持少量準確的說明，比持續累積更長的規範有用。

### 4. 型別工具已建立，但保障仍有邊界

Pyright 有檢查整個 `app` 與 `tests`，這是優點；目前設定是 `basic`，共用 Repository 仍有 `Any` 與未具體化的 SQLAlchemy 型別。因此「型別檢查通過」代表目前設定下沒有檢查出的錯誤，不能理解為每個資料轉換都已被嚴格證明。

證據：[pyproject.toml:41](../pyproject.toml#L41)、[base_repository.py:27](../app/shared/base_repository.py#L27)、[base_repository.py:114](../app/shared/base_repository.py#L114)。

下一步可以在真正要修改的查詢或 DTO 邊界，把已知形狀的 `dict[str, Any]` 收斂成具體型別。讓工具逐步減少你需要在腦中記住的假設即可，沒有必要為了設定名稱一次大改全部 feature。

### 5. 備份流程完整，還原能力仍需要實測

你的備份不只做 PostgreSQL dump，也包含 uploads，同批以 checksum manifest 作為完成標記，遠端上傳成功後才更新 `last_success`。部署有健康檢查，Docker runtime 使用非 root 使用者，這些都有實作證據。

證據：[backup.sh:60](../deploy/scripts/backup.sh#L60)、[deploy.sh:35](../deploy/scripts/deploy.sh#L35)、[Dockerfile:33](../Dockerfile#L33)。

目前還原手冊也坦白寫出：RPO 目標依賴排程成功、沒有自動備份告警，完整 production 還原的 RTO 尚未量測。這是值得保留的誠實，但也指出下一個很有價值的練習。[backup-and-restore.md:16](operations/backup-and-restore.md#L16)

用隔離環境做一次完整還原，確認資料、檔案、migration、登入與舊 token 作廢流程，並記錄所花時間。這能直接回答「自己長期累積的資料，出事後能不能救回來」。本次沒有操作正式資料或執行還原。

### 6. 發版保障仍依賴你的記憶與紀律

目前 GitHub Actions 走 build → deploy，沒有自動測試 job；known-design §48 已說明由你在本機執行檢查後再打 tag。這是既有接受的個人維運選擇，本次不把它重新列成缺陷。[deploy.yml:14](../.github/workflows/deploy.yml#L14)、[known-design §48](decisions/known-design/operations.md#48-release-gate-is-manual-the-deploy-workflow-has-no-automated-test-job)

如果你想把下一次練習放在交付流程，可以先自動化 Ruff 的唯讀檢查、Pyright，以及不依賴真實資料庫的單元測試。之後有需要再建立整合測試資源。這個順序能用較小的維護成本降低漏跑檢查的機率。

## 以目前規模來看，哪些取捨合理

| 目前選擇 | 我的看法 | 何時重新評估 |
|---|---|---|
| Feature-Oriented Architecture，維持單一後端 | 適合一人維護與目前的跨功能交易 | 出現明確的獨立部署或責任分工需求 |
| 本機檔案儲存，加上異機備份 | 在現有單機部署下可理解、可維護 | 儲存量、備份時間或多主機需求改變 |
| 公共 FoodItem／Exercise 暫不保留完整 Wiki 版本史 | 在少量可信 User 的前提下合理 | 開放陌生使用者或開始需要追溯修改 |
| 低流量下保留部分直接查詢與迴圈 | 以實測瓶頸決定是否優化是合理做法 | 延遲、記憶體或維運時間已影響使用 |
| Note 的離線冪等寫入尚未實作 | 已明確記錄，可作為功能邊界 | 真正開放 Note 離線重送前必須補齊 |
| Chat 的 Web Push 仍在 WS 收訊流程內等待 | 是已知延遲限制，需持續記得 | 聊天開始有實際併發與慢推播裝置 |

後兩項分別記於 [ADR-0007](adr/0007-pwa-offline-sync-full-module-rollout.md) 與 [known-design §47](decisions/known-design/chat-and-push.md#47-chat-offline-push-is-dispatched-synchronously-inside-the-ws-receive-loop-m-10-deferred)。目前的個人規模讓一些取捨成立；若日後對外開放，就要重新檢查這些前提。

## 接下來的投入順序

| 優先順序 | 建議工作 | 完成時應能證明什麼 |
|---|---|---|
| 1 | ~~修正 M-EVAL-01，補 date_invite 的真實 API 回歸測試~~（已完成） | 刪除後三個 guest 入口都失效，沒有新的資料異動——已用真實 PostgreSQL API integration 測試驗證，見 current.md |
| 2 | 補一條 date_invite 的完整生命週期測試 | host 與 guest 看到的狀態一致，權限與日期邊界經過 DB 驗證 |
| 3 | 在隔離環境做一次備份還原演練 | 備份能還原成可用系統，並知道實際耗時（2026-10-01：本機隔離還原已完成並記錄；RTO 已決議不設目標，不再列必做的計時演練） |
| 4 | 下一次改功能時同步補總覽與領域文件 | 新功能與既有決策的現況能被快速找到 |
| 5 | 按修改需求逐步整理 Insights | 改一項計算規則時，需要理解的範圍變小 |
| 6 | 想練交付自動化時，加上最小 CI 品質關卡 | 忘記本機檢查時，流程仍有基本保障 |

前三項對目前專案的價值較直接。後三項可以融入日常開發，不需要先停止全部功能開發，做一輪大規模架構整頓。

## 對你的自學成果，我會怎麼評價

從這份作品可以看到，你已經練習到以下能力：

- 把生活需求轉成有約束的資料模型，例如 Fork／Snapshot 與 Account hierarchy。
- 規劃程式責任，讓跨 feature 協調有明確位置。
- 思考重送、部分失敗、權限撤銷與檔案補償。
- 用測試保護持久化結果與錯誤後的狀態。
- 維護 migration、部署與備份，並記錄設計取捨。

接下來適合把「思考練習」再往前推一步：每新增一個功能，先寫下它最不能被破壞的三個條件，再驗證新增、修改、刪除、失敗與重試時是否都成立。例如邀請被刪除後不能再透過舊連結寫入，就是很具體的一個條件。

你也可以每次只選一個問題練深：用兩條真實 DB 連線驗證一個競態、量測一個實際慢查詢、完成一次還原，或讓一個複雜流程更容易修改。這些練習都能沿用你已經有的功能，不需要一直新增模組才算進步。

若日後要展示這個專案，我會選三個故事來說明：**FoodItem 的歷史保存、Finance 的交易一致性、檔案與資料庫之間的失敗補償**。把需求、踩過的問題、取捨和測試結果講清楚，會比列出使用了多少技術更能呈現你的思考。

## 評價信心與限制

以下分數只描述本次已檢視的工程證據，滿分 5 分；不是對開發者的評分，也不是正式上線認證。

| 面向 | 抽查評分 | 信心 | 主要依據與限制 |
|---|---:|---|---|
| 領域正確性 `BE-01` | 3／5 | 中 | Snapshot、Account、狀態流程有設計；M-EVAL-01 當時顯示生命週期缺口，已於同日修復並驗證，原分數未逐一重算 |
| 權限與隱私 `BE-02` | 3／5 | 中 | Cookie、epoch、owner 邊界有實作及部分整合測試；邀請刪除後的存取撤銷缺口已修復並驗證，原分數未逐一重算 |
| 資料一致性與併發 `BE-03` | `N/R` | 低（全域） | Finance 有良好局部證據；未逐功能驗證真實併發與故障交錯 |
| API 契約 `BE-04` | 3／5 | 中 | 有 schema、Decimal、PATCH null 與契約測試；邀請刪除行為與文件不一致 |
| 持久化與效能 `BE-05`／`BE-07` | `N/R` | 低（全域） | migration 在測試中可從空 schema 升至 head；未驗證所有舊資料遷移、執行計畫或容量 |
| 外部整合可靠性 `BE-06` | `N/R` | 低（全域） | 已讀 timeout、補償與重連；未對真實外部服務做故障演練 |
| 架構與型別 `BE-08` | 4／5 | 中 | 邊界一致、工具通過；大型計算檔案與通用型別仍有整理空間 |
| 測試保障 `BE-09` | 4／5 | 中 | 1,550 案例通過，代表性 assertions 有品質；新 feature 跨層測試不均 |
| 維運與恢復 `BE-10` | `N/R` | 低（實際復原） | 有可執行的流程與手冊，但未取得本次正式環境還原實證 |

**正式稽核整體狀態：未完成，不合計總分。** 仍有關鍵面向為 `N/R`；M-EVAL-01 已於評價當日稍晚修復並驗證，原本會把整體等級限制在 C／79 以下的 Medium 閘門已解除。這個發版風險規則與前面的自學成果評價衡量的是不同事情。

本次沒有檢查前端實際體驗、跨端契約、正式機設定、真實使用量、醫學公式有效性或所有安全攻擊面。全套測試通過，也不等同未測路徑沒有問題。

本次交付已完成；M-EVAL-01 已於同日修復並驗證（見 [current.md](code-review/current.md)），無待續接項目。
