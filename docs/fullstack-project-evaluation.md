# Fatkai 全端個人專案技術與架構評價

> **歷史評價，非待辦清單（2026-10-02 對齊）**：本文件保留 2026-09-22 的評價與分數，現況見 [current.md](code-review/current.md)。已確認缺陷均已修復或決議；備份已記錄還原，RTO 已決議不設目標、不排程計時演練，見 [Recovery Contract](operations/backup-and-restore.md#recovery-contract)。下方舊建議不自動成為新的續審或實作任務。

評價日期：2026-09-22。對象：同一位維護者開發的後端與前端，合併視為一套產品。

**我的整體判斷：這是一個完成度高、具有實際工程深度的個人全端作品。最值得肯定的是資料與權限的設計、兩端的責任分層，以及已有實測支持的測試投入。下一階段最有價值的工作，是把跨端一致性、真實裝置行為與故障恢復驗證補完整。**

本次也確認了一項需要先修正的同步問題：特定分頁中斷情境會讓 Local Mirror 漏資料。它影響可靠性評價，但不抹去整個專案已經具備的優點。

> **後續更新（2026-09-22，同日稍晚）：M-FS-01 已依方案 A（整輪成功才保存游標＋執行互斥鎖＋舊裝置一次性補漏）修復並驗證，Medium 閘門限制已解除。**本節保留評價當時的原始敘述與重現方式作為紀錄；修復範圍、測試證據與仍存在的限制見 [目前待處理的審查紀錄](code-review/current.md)「M-FS-01 修復內容」。

> **後續更新（2026-10-01）**：本評價是 2026-09-22 的快照，原意見不改寫。其後的進展：Pull sync 另補了「第一頁回看 60 秒、游標取 max 不倒退」（後端 known-design §64 的晚提交寫入問題，前端 `pullSyncCursor.ts`）；全專案審查（`fatkai-api/docs/code-review/archive/2026-10-01_nathan-review-full-project.md`）與前端 code review 的可直接處理項目都已修復；備份還原已做本機隔離演練（RTO 已決議不設目標，不排程計時演練）；前端跨分頁 owner barrier（H-001 殘餘）依 known-design §34 刻意暫不做。

## 1. 先看需要處理的問題

### M-FS-01：Pull sync 在分頁中斷後，可能漏掉相同更新時間的資料

**嚴重度：Medium；狀態：已依方案 A 修復並驗證（見上方後續更新）。**

後端用 `updated_at > since` 選出增量資料；前端每完成一頁，就保存該頁的最大 `updated_at`。這兩個做法合在一起，沒有完整表示「同一個時間點抓到哪一筆」。

可重現的順序：

1. 伺服器有 101 筆更新時間同為 T 的資料，每頁 100 筆。
2. 前端完成第一頁，Local Mirror 有 100 筆，並保存游標 T。
3. 第二頁因網路中斷而失敗。
4. 再次同步從 `since=T` 開始；第 101 筆不滿足 `updated_at > T`，因此不會被回傳。

**影響是本機資料不完整，伺服器原始資料仍然存在。** 漏掉的資料若沒有再次更新，單靠相同增量流程不會補回；依賴 Local Mirror 的列表與統計也會受到影響。相同游標設計亦需要驗證 tombstone 的漏取情境。

| 證據 | 說明 |
|---|---|
| `BE:app/shared/base_repository.py:134`、`:149` | 增量條件只保存時間；`id` 雖參與排序，沒有參與續傳條件。 |
| `BE:app/database/base.py:48` | `updated_at` 沒有唯一性限制，資料模型允許多筆相同時間。 |
| `BE:app/features/health/repositories/body_metric_log_repo.py:137` | Body Metric 確實使用這個共用查詢。 |
| `FE:src/features/body-metric/offline/pullSync.ts:63`、`:73` | 每次從 page 1 開始，每頁完成就保存時間游標。 |
| `FE:src/features/finance/offline/pullSync.ts:98` | Finance Account 有相同分頁／游標模式，修正時需一起盤點。 |
| `FE:src/core/offline/syncOrchestrator.ts:55` | 後端最新時間等於本機游標時，協調器會判定不需再 pull。 |

**本次驗證方式：** 直接讀取並轉譯現有的 `syncFromServer()`，使用記憶體儲存替身，以及按照後端條件實作的 API 替身，注入第二頁斷線。實際函式在重試後仍只有 100 筆，第 101 筆缺席。這是前端原函式的隔離重現，尚未以真實 HTTP、PostgreSQL 與瀏覽器共同重現，也沒有證據顯示正式資料已遇到此情境。

建議先補這個明確案例的回歸測試，再決定修正協定。整輪完成才提交游標可以處理這個特定中斷案例；完整設計還要處理穩定的 `(updated_at, id)` 續傳、同步期間的資料變動與晚提交交易。**單純把 `>` 改成 `>=`，或只加入排序鍵，都不足以直接宣稱整套同步已正確。**

目前問題追蹤以 [current.md](code-review/current.md) 為準。本文件是本次評價快照，不作為第二份持續更新的待辦清單。

## 2. 評價範圍與可信程度

這次是整體作品評價，加上代表性流程的程式碼追蹤與實測；不是每一行程式都完成安全稽核。

重現本次評價的基準：

| 專案 | 版本與基準 | 本次位置 |
|---|---|---|
| 後端，本文簡稱 `BE` | v0.25.1，`6558e212c5cc6203a8a952942030e5c44e2f82f9` | 本 repository，起始工作樹乾淨。 |
| 前端，本文簡稱 `FE` | v0.36.1，`0eee7d9b24a41ff38656cdea2382fee0cc316f6b` | 使用者提供的 `/home/tung/Desktop/learning/williamkai-vue-frontend`，起始工作樹乾淨。 |

下文 `BE:`／`FE:` 後方都是各自 repository 的相對路徑及實際讀取的行號；行號固定對應上述基準。

| 檢查面向 | 本次覆蓋 | 信心與限制 |
|---|---|---|
| `BE-01` 業務規則 | auth、Body Metric、Finance、DateInvite 代表性流程；參照 Fork／Snapshot ADR。 | 中；未逐項重新稽核所有 Feature。 |
| `BE-02` 安全與權限 | Cookie、refresh、permission epoch、Module guard、owner scope、訪客撤銷。 | 中；部分路徑有測試證據，未做完整滲透測試。 |
| `BE-03` 交易與同步 | Finance 寫入、Body Metric 冪等、File 補償、同步分頁。 | 中；M-FS-01 有隔離重現，未全面測試分散式併發。 |
| `BE-04` API 契約 | auth、Body Metric sync、DateInvite 無效連結；兩端呼叫與處理路徑。 | 中；沒有全 API 自動差異比對。 |
| `BE-05` 持久化 | owner-scoped 查詢、明確 loader、測試用 migration／savepoint harness。 | 中；未逐份稽核 43 份 migration 的舊資料轉換。 |
| `BE-06` 故障處理 | Redis 驗證失敗、refresh 失敗、離線重試、File commit 補償。 | 中；外部服務故障多依實作與既有測試判斷。 |
| `BE-07` 效能 | 前端正式建置與 chunk／precache 大小；後端查詢結構抽查。 | 低；無正式流量、壓測、EXPLAIN 或瀏覽器效能量測。 |
| `BE-08` 架構與型別 | 兩端目錄盤點、代表性垂直流程、靜態掃描、型別與 lint 檢查。 | 中；沒有逐檔確認所有依賴方向。 |
| `BE-09` 測試 | 兩端全套既有測試實跑，抽讀關鍵 assertions。 | 高於僅有靜態證據；不等於所有案例都經人工審核。 |
| `BE-10` 維運 | Dockerfile、部署 workflow、migration 入口、備份腳本與還原手冊。 | 中；未操作正式環境或實際還原。 |
| 前端 UI／UX | Vue template、狀態提示、錯誤與本機模式文案。 | 只評程式結構；視覺品質、無障礙與手機手感未實測。 |

## 3. 各面向評分

採 0～5 分：5 代表強控制且有充分驗證；4 代表結構穩健；3 代表有實質缺口或防線不完整；2 以下代表明顯弱點。`N/R` 表示證據不足。這是作品成熟度評價，不是你的能力百分位或職級認證。

| 面向 | 分數 | 信心 | 評價依據與主要限制 |
|---|---:|---|---|
| 技術選型與個人專案適配 | 4/5 | 中 | Vue／FastAPI／PostgreSQL 能支撐目前需求；工具角色清楚，維護面較廣。 |
| 後端架構 | 4/5 | 中 | Service／Use Case／Repository 責任清楚，交易邊界有落實。 |
| 前端架構 | 4/5 | 中 | Feature、composable、API、展示元件分層，可單獨測試。 |
| Domain 建模 | 4/5 | 中 | 權限、Snapshot、資金階層、邀請生命週期有具體規則。 |
| 安全與資料隔離 | 4/5 | 中 | Cookie／epoch／owner scope／登出撤銷有實作與測試；未全量稽核。 |
| 資料一致性與併發 | 3/5 | 中 | 後端交易設計較強；跨端 M-FS-01 當時拉低整體保證，已修復並驗證，原分數未逐一重算。 |
| API 與跨端契約 | 3/5 | 中 | 代表性契約一致，但型別各自維護；同步協定的可重現缺口（M-FS-01）已修復，原分數未逐一重算。 |
| PWA 與離線能力 | 3/5 | 中 | 已有實際 push／pull、冪等、衝突狀態；續傳缺口（M-FS-01）已修復，仍待補實機驗證。 |
| 型別與靜態品質 | 4/5 | 中 | 兩端型別、lint 通過；後端 Pyright 仍是 basic，部分邊界使用 `Any`。 |
| 測試工程 | 4/5 | 高，限本次已跑範圍 | 4,291 個測試通過，包含真實後端資源與前端狀態測試；跨端實機證據不足。 |
| 故障處理 | 3/5 | 中 | 有補償與重試邊界，但多資源同步仍需更完整故障注入。 |
| 部署與可重建性 | 4/5 | 中 | lockfile、固定 image digest、非 root、migration 啟動流程具體。 |
| 備份恢復與營運驗證 | 3/5 | 中 | 有 recovery set 與 runbook；RTO 尚未量測，備份成功仍需人工確認。 |
| 文件與維護成本 | 3/5 | 中 | ADR／Domain／規範完整；部分文件互相矛盾，大型雙端計算模組增加同步成本。 |
| UI 狀態與互動結構 | 4/5 | 中 | loading、失效連結、提交互斥、本機模式有對應介面。 |
| 實際視覺／無障礙／手機體驗 | N/R | 低 | 未開瀏覽器逐頁操作，不能從 template 推論完成品質。 |
| 實際效能與容量 | N/R | 低 | 建置成功與檔案大小不能代替真實延遲及負載量測。 |
| 產品吸引力與長期使用價值 | N/R | 低 | 功能完整度可見，留存、使用頻率與使用者回饋沒有本次證據。 |

**本次不提供一個混合所有項目的百分制總分。** 關鍵效能與實機證據不足，整體稽核等級為「未完成」；M-FS-01 已於評價當日稍晚修復並驗證，原本會把整體等級限制在 C／79 以下的 Medium 閘門已解除。這是可靠性閘門，不代表個人作品的學習成果只值 C。

## 4. 技術選型：有目的地組合工具

後端是 Python／FastAPI、Pydantic、SQLAlchemy async、PostgreSQL、Redis；前端是 Vue 3、TypeScript、Vite、Pinia、Element Plus、Tailwind、Dexie 與 PWA。外部能力包含 Google OAuth、Turnstile、Resend、Sentry 與 Web Push。

這套選型的價值在於工具有對應需求：PostgreSQL 管持久化與交易，Redis 管短期狀態及撤權，Dexie 管 Local Mirror，PWA 管安裝與離線入口。不是所有需求都塞進同一個 store 或同一個 Service。

對單人維護而言，**模組化單體是適合目前規模的方向**。後端可以集中部署、統一交易，程式內又保有 Feature 邊界。現在更值得投資的是可靠性與減少重複維護，拆成更多服務會增加部署和資料一致性工作。

需要留意的是工具總量：圖表、Markdown runtime、PWA、即時聊天與多種第三方登入／通知，都有自己的升級與故障模式。維護優先序應隨實際使用頻率決定。

依據：`BE:pyproject.toml:1`、`BE:Dockerfile:4`、`FE:package.json:1`、`FE:vite.config.ts:95`。

## 5. 後端架構：這是強項

```mermaid
flowchart TD
    V[Vue 頁面與元件] --> C[Feature composable]
    C --> A[Feature API 與 HTTP client]
    A --> E[FastAPI Endpoint 與權限守衛]
    E --> S[Service 或 Use Case]
    S --> R[Repository]
    R --> P[(PostgreSQL)]
    E --> X[(Redis 驗證狀態)]
    C --> L[(Dexie Local Mirror)]
    L <--> Y[同步協調器與各 Feature push／pull]
    Y <--> A
```

分層有實際行為支持。以 Finance 為例，`create_transaction()` 先呼叫未提交路徑、建立回應，再完成一次 commit；PATCH 同時處理舊餘額反轉、新餘額套用及 Goal 狀態。Account Repository 的鎖定查詢也帶 `user_id`，沒有把授權完全交給 UI。

File 上傳更加分：`commit_or_cleanup()` 考慮 commit 被取消時結果不確定，會重新確認資料是否已落地，避免清掉其實已成功提交的檔案。這顯示實作有處理「部分完成」的意識。

本次靜態搜尋沒有找到 Repository commit、Endpoint 直接匯入 provider 內部、業務層直接呼叫 `datetime.now()` 的命中。這支持規範已有落實，但搜尋結果本身不是全程式正確性的證明。

值得漸進改善的是計算與協調的界線。Insights 後端檔案有 1,326 行，雖然已有內部資料結構及小函式，仍適合沿「取資料、日期序列、計算、輸出組裝」分開閱讀與修改。拆分應跟著責任與修改原因走，不必為了行數把流程切碎。

依據：`BE:app/features/finance/services/finance_transaction_service.py:62`、`:109`，`BE:app/features/finance/repositories/finance_account_repo.py:89`，`BE:app/features/file/services/file_service.py:102`，`BE:app/use_cases/insights/get_energy_balance_insights.py:1`。

## 6. 前端架構：狀態與畫面大致有界線

Body Metric View 主要組裝 composable 的狀態與事件；DateInvite 的 API 呼叫與提交互斥放在 composable；HTTP client 集中處理 Cookie、refresh queue 與錯誤。這讓相同類型的問題有固定位置可查。

同步架構也有不錯的方向：Feature 自己註冊 push／pull，協調器保留 registry 與調度，不需要把每個 Feature 的執行程式硬編進核心檔案。Finance 又依 Account／Category／Budget／Goal／Transaction 的依賴順序同步。

較大的維護成本集中在同一個 composable 同時處理線上與離線兩條路徑：例如 `useWorkoutLog.ts` 608 行、`useFinanceTransactions.ts` 575 行。未來修改若持續需要同時理解表單、鏡像、API、衝突與提示，可考慮在 Feature 內先整理資料操作介面，讓頁面狀態只面對穩定操作。這是漸進整理方向，尚未證明需要整體重構。

Auto-import 能降低樣板，但會增加閱讀時的隱性依賴。核心流程與跨 Feature 邊界保留明確 import，會比一律追求省略 import 更好查。

依據：`FE:src/features/body-metric/views/BodyMetricView.vue:1`，`FE:src/features/date-invite/composables/useDateInviteGuestView.ts:18`，`FE:src/core/http/request.ts:78`，`FE:src/core/offline/syncOrchestrator.ts:45`，`FE:src/features/finance/offline/registerSync.ts:26`，`FE:vite.config.ts:55`。

## 7. Domain 與資料設計：能看見業務思考

我最肯定下列設計：

| 設計 | 解決的問題 | 本次證據 |
|---|---|---|
| Module 與 Role 分開 | 一般能力授權與管理員身份有不同語意。 | `BE:app/api/dependencies/guards/permissions.py:8`；ADR-0001。 |
| Fork 與 Snapshot | Public FoodItem 後續編輯不應悄悄改掉歷史 DietLog。 | ADR-0002；本次以設計文件理解，未重新逐路徑驗證 nutrition 實作。 |
| Finance Account 家族餘額 | 父 Account 自有餘額與子 Account 加總分開，避免淨資產重複計算。 | ADR-0005；`BE:tests/integration/api/test_finance_reporting_api_integration.py:95`。 |
| DateInvite／Guest／Response 狀態 | Finalize、RSVP、撤回與刪除有生命週期。 | `BE:app/features/date_invite/services/date_invite_guest_service.py:43`；API lifecycle 測試。 |
| owner-scoped `client_uuid` 冪等 | 網路結果不確定時，重送建立請求可回到同一資源。 | `BE:app/features/health/services/body_metric_service.py:115`。 |

這些設計比 Feature 數量更能證明實作深度。真正的難處在於：既要允許資料變動，又要保住歷史與授權不變量。

Numeric 與日期也有明確方向。後端 Body Metric 使用 Decimal 正規化，Finance 查詢把使用者選的日期轉成台北日界線。對這種跨日紀錄與金額運算的產品，統一語意比零散修補個別畫面更重要。

依據：`BE:app/features/health/services/body_metric_service.py:207`、`:236`，`BE:app/features/finance/services/finance_transaction_service.py:70`。

## 8. 安全：核心控制有落地，結論仍有邊界

已確認的優點：

- 後端只接受 Cookie 驗證；前端主請求與 refresh transport 都使用 `withCredentials`。
- JTI blacklist 與 permission epoch 分別處理單張 token 撤銷和舊權限失效。
- Module 由後端 guard 檢查，前端路由控制主要提供使用體驗。
- Finance／Body Metric 代表性資源查詢帶 owner scope。
- DateInvite 刪除後，Guest token 查詢會排除已刪除的父邀請；前端有對應失效連結畫面。
- 資料庫錯誤有穩定回應與 log／Sentry 去識別處理。

對這些判斷，我有抽讀實際 assertion：登入／換證／登出測試確認 Cookie 輪替與舊 token 遭拒；前端測試確認同一波過期請求只 refresh 一次；DateInvite 測試確認刪除後各訪客端點 404 且歷史資料未變。

目前尚不能據此宣稱整站沒有 XSS、CSRF、IDOR 或第三方套件漏洞。未檢查所有公開入口、部署中的 header／CSP，也沒有做依賴漏洞資料庫掃描。ADR-0004 的 same-site Cookie 前提，若改成 cross-site 部署，必須一起重新評估。

依據：`BE:app/api/dependencies/guards/auth.py:12`，`BE:app/features/auth/services/auth_service.py:65`，`BE:app/core/setup/monitoring.py:105`，`BE:tests/integration/api/test_auth_api_integration.py:83`，`BE:tests/integration/api/test_date_invite_api_integration.py:44`，`FE:src/core/http/request.spec.ts:199`。

## 9. 跨端契約與離線：最值得持續投入的地方

兩端已對齊的代表性契約包括 Cookie／refresh、Body Metric 的 `client_uuid` 寫入，以及 DateInvite 的無效連結處理。前端遇到 403、409、404 也會依同步狀態採不同處置，不是所有失敗都無限重試。

PWA 因而是這個作品的亮點，也提高了維護難度。同一份資料現在有伺服器與裝置兩種生命週期；測試兩邊各自通過，仍可能遺漏 M-FS-01 這種協定組合問題。

另外，Insights 的計算在 Python 與 TypeScript 各有一份：後端 1,326 行，前端 1,094 行。前端也有 BMR 計算與 round helper。**兩端公式、缺值、日期與捨入規則需要共同的可執行範例。** 本次抽讀的測試各自建立輸入與預期值，沒有取得同一批資料實際跨兩個 runtime 比對的證據。

建議優先建立一組版本化的 JSON 案例：輸入相同日期、Body Metric、DietLog 與目標條件，兩端各自運算後比對約定欄位與精度。API DTO 則可以先針對高變動 Feature 建立 OpenAPI 衍生型別或契約比對流程；型別生成仍不能取代同步與生命週期測試。

Local-Only 模式要當成產品資料保存承諾來驗證。現在 Finance 已明確提示「資料只存在這台裝置」，換帳號也會清除 Local Mirror。這有助於隔離資料；相應的換機、清除瀏覽器資料、換帳號及匯出／復原體驗，值得安排一次完整驗收。

依據：`FE:src/features/body-metric/offline/pushQueue.ts:69`，`FE:src/features/analytics/offline/insightsCompute.ts:1`，`FE:src/features/body-metric/offline/bmrCalculator.ts:32`，`FE:src/features/analytics/offline/insightsCompute.spec.ts:47`，`FE:src/features/finance/views/FinanceView.vue:19`，`FE:src/core/offline/localMirrorOwnership.ts:23`。

## 10. 測試：已有厚度，下一步補跨邊界驗證

本次實際執行結果：

| 檢查 | 結果 |
|---|---|
| 後端 `uv run ruff check .` | 通過。 |
| 後端 `make typecheck` | 0 errors、0 warnings；另有工具新版提示。 |
| 後端 `make test` | **1,559 passed**，125.95 秒，3 個相依套件棄用 warnings。 |
| 前端 `npm run type-check` | 通過。 |
| 前端 `npm exec -- eslint .` | 通過，沒有使用 `--fix`。 |
| 前端 `npm run test:run -- --maxWorkers=4` | **419 檔、2,732 passed**，51.16 秒。 |
| 前端 `npm run build-only` | 通過，產生 PWA；有 chunk 大小與 Browserslist 資料過期提示。 |
| 同步邊界最小重現 | M-FS-01 成立（評價當時）：重試後 101 筆伺服器資料只落入 100 筆 Local Mirror；已於同日修復並以相同案例驗證通過，見 current.md。 |

後端測試不是全部以 mock 代替資料庫。Harness 使用正式 Alembic 升級路徑，並用 outer transaction／savepoint 隔離案例；資源安全門會檢查 dedicated test PostgreSQL／Redis，這對會清理資料的整合測試很有價值。

前端測試也涵蓋 refresh queue、路由、Dexie 與換帳號清理等狀態行為。這些比單純檢查元件能否 mount 更有保障。

目前前端執行環境是 jsdom，本次有三次「跨文件 navigation 未實作」提示，測試仍通過。它提醒我們：真實跳頁、Service Worker 升級、PWA 安裝、瀏覽器儲存與手機行為，不能由這份測試結果全部代替。本次未找到已配置的 Playwright／Cypress 流程，也未執行瀏覽器 E2E。

前端 coverage 設有 statements 88、branches 81、functions 79、lines 90 的門檻；**這是設定，不是本次量測結果**。這次未跑 coverage，因此不宣稱兩端實際覆蓋率。

下一批測試應優先驗證：同步中斷後續傳、兩台裝置修改／刪除、PWA 升級、換帳號、登入過期後重新操作。它們比繼續增加容易通過的單一路徑案例更直接補上目前的證據缺口。

依據：`BE:tests/support/integration_database.py:37`、`:53`，`BE:tests/support/integration_resources.py:45`，`FE:src/core/http/request.spec.ts:199`，`FE:src/core/offline/localMirrorOwnership.spec.ts:71`，`FE:vitest.config.ts:33`。

## 11. 效能與規模：先量測，再優化

這次建置觀察到主 `index` JS 約 615.73 kB、gzip 213.51 kB；兩個 ApexCharts 相關 chunk 約 518／527 kB；PWA precache 205 個項目，合計 3,837.49 KiB。這些數字值得追蹤，但**不等於首頁實際傳輸總量，也不直接代表載入慢**。

前端已把 Vditor 進階 runtime 排除於 precache，顯示有考慮安裝成本。下一步適合量測冷啟動、首次開圖表與低階手機操作，再決定哪些依賴應延後載入。既有 known-design 已接受部分大型 chunk，這次不重列為新 bug。

後端採 async、loader 與分頁，提供了調整效能的基礎；但設定四個 worker 或每個 worker 的 connection pool，不能直接推算服務容量。個人低流量可接受的完整歷史查詢，也不等於資料長大後仍有同樣延遲。

建議從三個你最常用的操作記錄 p50／p95、查詢次數與資料量；例如開啟飲食頁、Finance 報表、首次同步。先找出真實慢點，再考慮索引、查詢縮減或 bundle 調整。

依據：本次 Vite 建置結果，`FE:vite.config.ts:119`，`BE:app/database/postgres.py:15`，`BE:deploy/scripts/entrypoint.sh:10`；known-design §32。

## 12. 部署、備份與維運：有基礎，但需要演練證據

後端 Dockerfile 有固定 image digest、`uv sync --frozen`、非 root 使用者與 healthcheck；啟動入口先跑 Alembic，再啟動服務。這些讓執行環境與部署行為較容易重建。

部署 workflow 會 build／push／deploy，但沒有自動測試 job。兩端文件都把品質檢查視為維護者的手動 gate。對單人專案這是已知取捨；隨著測試規模增加，自動執行 lint／型別／不需外部資源的測試，會有降低漏跑成本的價值。這不是本次新增的缺陷。

備份設計比只做 SQL dump 更完整：DB、uploads、checksum 構成同批 recovery set，而且有還原手冊。限制也寫得清楚：跨 DB／檔案為 best effort，RPO 24 小時有排程成功前提，RTO 尚未量測。

我會把「隔離環境完整還原一次，記錄花多久、檢查帳號／交易／圖片是否可用」排在更多架構重構之前。再加上備份過期提醒，才能把手冊轉成可觀察的恢復能力。伺服器備份也不能替代尚未上傳的 Local-Only 資料備份。

依據：`BE:Dockerfile:4`、`:33`，`BE:deploy/scripts/entrypoint.sh:4`，`BE:.github/workflows/deploy.yml:14`，`BE:docs/operations/backup-and-restore.md:7`，`BE:docs/decisions/known-design-decisions.md:877`，`FE:docs/decisions/known-design-decisions.md:230`。

## 13. 文件、規模與個人維護成本

本次盤點的大小如下；這些數量只描述範圍，不作為品質加分：

| 指標 | 後端 | 前端 |
|---|---:|---:|
| Feature 目錄 | 12 | 18 |
| 應用目錄計算檔數 | 441 | 551 |
| 對應實體行數，含註解與空行 | 34,271 | 64,903 |
| 測試檔 | 151 個 `test_*.py` | 419 個 `*.spec.ts` |
| 上述測試檔行數 | 34,611 | 66,314 |
| migration 檔 | 43 | 不適用 |

計算方式：後端為 `app/**/*.py`；前端為 `src/` 中 `.ts`／`.vue`／`.css`／`.scss`，排除 `.spec.ts` 與 `.d.ts`，仍包含非 spec 的測試輔助檔。不計 node_modules、dist 或後端虛擬環境。

Domain 文件、ADR、known-design 與統一 agent 規則，是維護優點。它們能保存「為什麼這樣做」，避免後來的人或工具把刻意的取捨反覆改回去。

不過文件也已出現漂移：前端 `docs/offline-sync-status.md:119` 寫 Finance 沒有下載同步，實際 `src/features/finance/offline/registerSync.ts:26` 已註冊五種 pull。這是已確認的文件落差，沒有因此判定程式出錯；它說明同一功能的狀態不宜在太多地方各自敘述。

下一階段的維護原則可以是：新能力增加時，至少補一份跨端契約證據；修改既有行為時，只更新一份權威狀態文件，其餘以連結引用。對個人專案，減少每次修改必須同步思考的地方，比增加更多抽象層更有用。

## 14. 產品與 UI：有完整流程，視覺評價仍待實看

從程式可見你有處理 loading、pending、提交互斥、無效邀請及本機模式提示。DateInvite 的多步互動、Finance 的不同頁籤、Body Metric 的歷史與同步狀態，也說明產品流程已超出單純表單 CRUD。

但功能橫跨健康、Finance、Note、Chat、DateInvite 與 Life Calculator，對單一維護者也是很大的測試面。如果主要目的是自己長期使用，應讓最常用的兩三條路徑得到最完整驗證；如果主要目的是作品展示，可選一條有代表性的完整流程說明設計取捨。

例如展示「離線新增 Body Metric → 恢復連線 → 冪等送出 → 切換裝置讀回」，能同時呈現前端狀態、後端契約、持久化與測試能力。展示 Finance 時，則可以解釋為什麼要鎖 Account、為什麼一次操作只有一次最終 commit。

本次沒有打開頁面觀察，因此不評配色、排版美感、鍵盤操作、色彩對比、圖表易讀性或手機手感，也不推論實際使用者會喜歡哪些功能。

依據：`FE:src/features/body-metric/views/BodyMetricView.vue:39`，`FE:src/features/date-invite/views/DateInviteGuestView.vue:141`，`FE:src/features/date-invite/composables/useDateInviteGuestView.ts:41`，`FE:src/features/finance/views/FinanceView.vue:19`。

## 15. 對你的技術能力，我會怎麼評價

**就這份作品呈現的能力而言，已能看出獨立完成複雜全端功能的實作深度。** 分層、交易、權限撤銷、離線同步與測試基礎，都有具體產物；可以作為中階全端工程實作能力的證據，部分資料一致性與測試設計值得深入展示。

我不會只根據程式量或套件數就判定資深職級。這份 repository 尚未提供多人協作、長期正式營運、重大事故處理或大規模容量規劃的充分證據；那些能力需要不同的觀察。

目前最明顯的成長方向，是把「已經做出來」推進到「能證明哪些情境一定正確，以及故障後如何恢復」。本次測試全過卻仍找到同步邊界，就是值得累積的工程經驗：測試數量是基礎，跨邊界的不變量才決定可靠性的上限。

## 16. 建議投入順序

| 順序 | 工作 | 完成時應拿得出的證據 |
|---|---|---|
| 1 | ~~修正 M-FS-01，盤點各 Module 的 pull 游標。~~（已完成） | 同 timestamp 跨頁、斷線重試、tombstone 都不漏資料的回歸測試——已用 101 筆同 timestamp 案例（body-metric）與共用邏輯層級的 tombstone 案例驗證，見 current.md。 |
| 2 | 建立少量跨端共用案例與 API 契約檢查。 | 同一組 JSON 在 Python／TypeScript 得到約定一致的結果；高變動 DTO 漂移會失敗。 |
| 3 | 補關鍵瀏覽器／PWA 流程。 | 登入換證、離線新增、重連、換帳號、版本升級在真實瀏覽器可重現通過。 |
| 4 | 做一次隔離還原演練。 | 完整 DB＋uploads 還原紀錄、實測 RTO、備份過期判斷。 |
| 5 | 將適合的品質 gate 自動化。 | 每次變更或發版都有可追溯的 lint／型別／測試結果。 |
| 6 | 收斂文件矛盾，沿修改熱點整理大型模組。 | 新維護者能找到唯一現況說明；局部規則修改不必理解整個千行模組。 |
| 7 | 量測使用頻率與效能，再決定新功能及優化。 | 常用路徑的延遲、失敗與操作回饋，能支持下一次投入。 |

如果近期只投入一輪，我會先完成 **同步正確性 → 跨端驗證 → 還原演練**。既有架構足以承接這些工作，這一輪的收益會直接體現在資料可信度與日後維護成本。第 1 項（M-FS-01）已於評價當日稍晚完成，下一步是第 2～4 項。

本次產出為評價與審查紀錄；沒有修改應用程式或 Pydantic schema。前端 build 產生的追蹤型別檔排版變動已還原，建置產物與工具快取保留在各工具原有位置。M-FS-01 已於同日修復並驗證，詳見 [current.md](code-review/current.md)。
