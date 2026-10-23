# Fatkai 全端個人專案技術與架構評價

評價日期：2026-10-23。對象：同一位維護者開發的 `fatkai-api` 與 `williamkai-vue-frontend`，合併視為一套產品。

本次取代 2026-09-22 的評價；舊結論與修復歷程由 Git 查閱。後端細節另見 [後端評價](project-evaluation.md)。

**本次作品評價已完成；已評範圍的全端綜合分數為 80／100，信心中。** 此為粗略的工程評價摘要；計分方式與未評範圍見文末。

評價前提為單一維護者、自有家用伺服器、少量本人與家人使用。需求適配、資料可信、操作方便與可承受的維護負擔是主要目標；不要求大團隊協作、商用 SLA、多機高可用或完整自動化交付，也不因這些機制不存在而扣分。

## 整體判斷

**這已是一個有工程深度、持續補強可靠性的個人全端作品。相較上次，最明顯的成長是：後端的新領域規則、前端的互動狀態、離線同步與跨端契約，開始有更多共同證據，而不只是兩端各自測試通過。**

後端以相同的 Feature 邊界承接 Coaching、Catalog Import、Food Recommendation 與 Image Transform；前端也有對應的同意、撤權、條件變更、過期回應與重試行為。OpenAPI 型別生成、Weight Trend golden data，以及共用 keyset pull sync，是此次最值得重新給予肯定的進展。

目前的主要挑戰是**單人維護整套狀態系統的成本**：線上與離線、不同帳號與分頁、前後端雙份計算、背景 Job 與檔案，都要維持一致語意。這個階段繼續沿用現有模組化單體合理；優先守住契約、常用工作流與適用邊界，比再增加技術種類更有價值。

本輪未新增確認的程式缺陷；前端既有 Vditor renderer 產品決策仍未結。本次未完成真實瀏覽器、手機、輔助科技或正式負載驗收，這些項目不從原始碼推測評分。

## 基準、分工與證據範圍

| 專案 | 版本 | 本次 commit | 起始工作樹 |
|---|---|---|---|
| 後端，本文簡稱 `BE` | v0.35.0 | `21bdd281b36bddd57a54498077e20e0ec3159c03` | 乾淨 |
| 前端，本文簡稱 `FE` | v0.45.0 | `e9a67db536fdcde404d04e2c6db4cbb438b173c6` | 乾淨 |

`BE:`／`FE:` 後方為各 repository 的相對路徑與本次實讀行號，固定對應上述 commit；不依賴舊電腦的目錄。後端連結則使用本 repository 的相對路徑。

由主 agent 統整，三個 agent 分別查後端領域／架構、前端／跨端實作、測試／維運。主 agent 再核對代表性來源、assertions 與重新生成產物。這是作品重新評價，沒有逐行安全稽核全部程式，也沒有修改應用程式或替使用者執行新的產品決策。

| 面向 | 本次實際覆蓋 | 信心與限制 |
|---|---|---|
| 領域與生命週期 `BE-01` | Finance、Coaching、Catalog Import、Recommendation／Blocklist、Image Transform、DateInvite 代表性流程 | 中；未逐功能重審全部入口 |
| 安全與資料歸屬 `BE-02` | Cookie／Module、relationship、owner 查詢、路由矩陣、Local Mirror 換帳號 | 中；沒有完整攻擊面／依賴漏洞掃描 |
| 一致性 `BE-03` | Finance／DateInvite 真實競爭、批次原子性、keyset pull、Job 終態與重送 | 中；未窮盡多裝置與故障交錯 |
| 契約 `BE-04` | 本次 OpenAPI→TypeScript 比對、Weight Trend 測資比對、代表性呼叫與 DTO | 中；生成仍部分採用，非全 API 瀏覽器驗收 |
| 持久化與效能 `BE-05`／`BE-07` | schema drift 測試、查詢／運算邊界、正式 build 與 precache | 全域評分證據不足；未全審舊資料遷移或量測負載 |
| 故障與架構 `BE-06`／`BE-08` | timeout／重試／補償、Feature／Use Case、composable／API／offline 層、型別與 lint | 中；未對真實外部服務注入故障 |
| 測試 `BE-09` | 兩端全套既有測試與關鍵 assertion 抽查 | 中；前端為 jsdom，Worker 有依賴跳過邊界 |
| 維運 `BE-10` | 部署前備份、手動 gate、Recovery Contract 與既有還原紀錄 | 中；本輪未操作 production 或重跑還原 |
| UI、裝置與產品價值 | template／狀態流程／Guide 測試 | 視覺、手機手感、可及性與長期使用成效未評 |

規模只用於交代維護負擔：後端 14 個 feature、574 個 `app/` Python 檔；前端 21 個 feature、760 個應用檔。前端應用檔計 `.ts/.vue/.css/.scss`，排除 `.spec.ts/.d.ts`；不能把生成型別、行數或測試數直接當作完成度。

## 相較 9 月，評價需要怎麼更新

| 主題 | 本次確認 | 評價改變 |
|---|---|---|
| M-FS-01 同 timestamp 分頁漏資料 | 共用邏輯已有整輪提交游標、互斥、補漏標記、keyset；同 timestamp 中斷重試有回歸 | 移除舊缺陷與「先修此問題」建議 |
| 晚提交與游標 | 第一頁回看 60 秒，保存值取 max，後續頁用 `(updated_at, id)` | 從一次性補丁演進為共用同步協定；仍有時間窗口前提 |
| 型別各自手寫 | 六個 Feature 的部分型別已採 OpenAPI；本輪重生檔與版控內容完全相同 | 契約已有可執行依據，仍未涵蓋所有 DTO |
| 雙端計算缺共用案例 | Weight Trend 有後端產生的 11 組案例，前端完整比對；本輪重生 JSON 一致 | 舊建議已有局部完成，剩餘計算規則須分別確認 |
| DateInvite 只有局部測試 | 完整 API lifecycle、撤銷舊連結、真實鎖競爭已存在 | 不再以它代表新功能跨層保障不足 |
| 只有個人 owner CRUD | Coaching 有同意版本、分享方向、解除與撤權；Recommendation／Blocklist 有獨立權限與狀態 | 產品規則與跨端狀態的深度增加 |
| 恢復仍未首次演練 | 已有本機隔離還原紀錄，部署前備份失敗會中止升版 | 移除「尚未首次演練」評語；完整 production 切換仍有未驗證項 |

同步證據：`FE:src/offline/sync/pullSyncCursor.ts:69`、`:128`、`:157`、`:202`；`FE:src/features/body-metric/offline/pullSync.spec.ts:177`、`:228`；[後端 keyset](../app/shared/base_repository.py#L142)。DateInvite 證據見 [刪除後撤銷](../tests/integration/api/test_date_invite_api_integration.py#L46)、[生命週期](../tests/integration/api/test_date_invite_api_integration.py#L157)、[鎖競爭](../tests/integration/api/test_date_invite_api_integration.py#L458)。

## 兩端責任邊界與技術選型

```mermaid
flowchart LR
    U[Vue 頁面] --> C[Feature composable]
    C --> A[Feature API／HTTP client]
    C <--> D[(Dexie Local Mirror)]
    D <-->|啟用同步時| Y[Feature push／pull sync]
    Y --> A
    A --> E[FastAPI Endpoint／guard]
    E --> S[Service／Use Case]
    S --> R[Repository]
    R --> P[(PostgreSQL)]
    S --> Q[(Redis Streams)]
    Q --> W[Image Transform Worker]
    W --> Q
    Q --> K[API result consumer]
    K --> S
```

Cloud-Synced 資料以伺服器為權威，Local-Only 資料由裝置保存；Worker 執行轉換並寫出檔案，結果須經 API 驗證後登記為 FileResource、更新 Job。Worker 不直接存取資料庫，這是清楚的責任邊界。[ADR-0008](adr/0008-background-workers-via-redis-streams.md)

Vue／TypeScript／Pinia 管頁面與應用狀態，Dexie／PWA 管本機與離線，FastAPI／Pydantic 管 API 邊界，PostgreSQL 管交易，Redis 管短期狀態與背景訊息。這些工具各有具體用途；代價是每種儲存、升版與故障模式都需有人理解。以目前個人維護範圍，選型合理，工具數本身不應加分。

## 現在最值得肯定的全端能力

### 1. API 契約已經有可重新產生的依據

本輪執行 `make openapi-export`，再以 FE 現有 openapi-typescript 7.13.0 輸出至暫存檔；44,115 行產物與 `src/core/types/generated/openapi.d.ts` 逐行一致。這是**本次兩個 commit 對生成型別的相容證據**，比只確認兩端 typecheck 通過更直接。

實際採用包括 Body Metric、Weight Trend、Coaching、Food Recommendation，以及 User preferences 與 Workout draft 的部分型別。Coaching 的 Template／Program／Override 請求也使用生成 alias。其餘仍有手寫介面；生成檔更新也仍要有人執行，未更新的檔案不會自己知道後端改了。

依據：[匯出程式](../scripts/export_openapi.py#L16)；`FE:package.json:13`；`FE:src/features/coaching/types/index.ts:65`；`FE:src/features/food-recommendation/types/index.ts:6`；`FE:src/features/analytics/types/index.ts:322`。

### 2. 共同計算案例已實際進入測試

`make weight-trend-golden` 會呼叫真實 `GetWeightTrendUseCase.execute`，用固定輸入產生預期輸出；本輪 11 組 JSON 與 FE fixture 解析後一致。FE 的測試則完整比較 `computeWeightTrend` 的 JSON 結果，涵蓋缺日、方向、達標、精度等案例。

這是一個適合個人雙端專案的做法：後端保持規則權威，前端保有離線運算能力，再用共同案例防止漂移。**保障目前只涵蓋這批 Weight Trend 案例**；Energy Balance／BMR 等仍不能一併宣稱已對齊。

依據：[後端 exporter](../scripts/export_weight_trend_golden.py#L61)、[known-design §77](decisions/known-design/health.md#77-weight-trend-is-computed-twice-backend-is-authoritative-the-pwa-re-implements-it)；`FE:src/features/analytics/offline/weightTrendCompute.spec.ts:56`。

### 3. 離線同步已處理多種不同的失敗語意

共用 pull 現在用 keyset 避免 offset 位移漏列，整輪完成才提交游標；有 pending 或依賴未解決的資料會阻擋游標，需使用者處理的 conflict 則不讓整輪永久重拉。第一頁回看與 max 保存值，也處理正常短交易晚提交的窗口。

這些規則有共用測試，並有 101 筆同 timestamp、第二頁失敗後重試的回歸。後端仍支援舊 offset 客戶端，並保留 tombstone；不能把新 FE 的保障套用到所有舊裝置或任意長交易。

換帳號也已有產品語意：不同 owner 或 owner 未知時重置鏡像，有未同步資料則可先確認並取消；同帳號重登保留資料。跨分頁完整 owner barrier 仍是明確接受不做的範圍，不能把目前 storage reload 當成所有在途同步的隔離屏障。

依據：[同步已接受邊界 §60／§64／§72](decisions/known-design/offline-sync.md)；`FE:src/offline/sync/pullSyncCursor.spec.ts:119`、`:192`、`:206`；`FE:src/offline/storage/localMirrorOwnership.ts:58`；`FE:src/offline/storage/localMirrorOwnership.spec.ts:93`、`:109`；`FE:docs/decisions/known-design-decisions.md:379`。

### 4. 新功能有從後端規則走到前端狀態

Coaching 後端以 active relationship 與 owner scope 取資料，撤權和解除各有不同效果；前端有同意版本 409 時重載內容、短暫故障不冒充失效連結，以及切換學員時丟棄舊回應的測試。這是完整工作流的證據，而不只是多了幾個頁面。

依據：[後端分享授權](../app/use_cases/coaching/trainee_workout_logs.py#L58)、[撤權測試](../tests/integration/api/test_coaching_workout_logs_api_integration.py#L137)；`FE:src/features/coaching/composables/useCoachingJoin.spec.ts:112`、`:155`；`FE:src/features/coaching/views/CoachingStudentView.spec.ts:116`。

Food Recommendation 也需要精確區分兩件事：**推薦查詢唯讀，使用者明確確認 Selection 後可另行建立 DietLog。** FE 改變範圍或篩選時會作廢舊結果；寫入失敗保留 Selection，重試沿用 `client_uuid`。BE 則把推薦運算與 Blocklist 寫入分開，後者只影響自己的結果。

依據：[後端推薦協調](../app/features/nutrition/use_cases/recommend_food.py#L60)、[個人排除隔離](../tests/integration/api/test_food_recommendation_blocklist_api_integration.py#L55)；`FE:src/features/food-recommendation/composables/useFoodRecommendation.ts:408`、`:471`；對應測試 `useFoodRecommendation.spec.ts:413`、`:430`。

Guide 的文章優先／失敗退回內建指南，也已有八頁內容與訪客入口測試。這有助於產品可理解性，但 section／alt assertions 不等於視覺、鍵盤或讀屏驗收。依據：`FE:src/features/home/composables/useGuideNavigation.spec.ts:59`、`:69`；`FE:src/features/home/views/guide/guideViews.spec.ts:80`、`:158`。

## 本輪重新執行的檢查

| 專案／命令 | 本次結果 |
|---|---|
| BE `uv run ruff check .` | 通過，未自動修正 |
| BE `make typecheck` | 0 errors、0 warnings |
| BE `make test` | **3,071 passed、1 skipped、3 warnings，324.35 秒** |
| FE `npm run type-check` | 通過 |
| FE `npm exec -- eslint .` | 通過，未自動修正 |
| FE `npm run lint:cycles` | 通過，未發現 Feature import cycle |
| FE `npm run test:run -- --maxWorkers=4` | **543 檔、4,292 passed，68.94 秒** |
| FE `npm run build-only` | 通過，8.20 秒；build 前後工作樹乾淨 |
| OpenAPI／Weight Trend 產物比對 | 本次重新產生；分別與前端版控檔逐行／JSON 比對一致 |

前端 Vitest 的 4 次「navigation to another Document 未實作」提示來自 jsdom，並非測試失敗。設定明確使用 jsdom，未找到 Playwright／Cypress E2E 配置；本輪沒有執行瀏覽器流程。既有 10 月 13 日人工驗證紀錄可供參照，不能當成今天重新操作的結果。依據：`FE:vitest.config.ts:47`、`FE:docs/code-review/current.md:5`、`FE:docs/testing.md:109`。

後端唯一 skip 是缺真實 Pillow 的 Worker pipeline module（該檔兩個測試函式未執行）；3 個 warnings 是 Starlette／HTTPX 與 Redis `setex` 棄用提示。兩端本輪均未量測 coverage；設定門檻不作為實際覆蓋率。後端未執行需 image-toon 重依賴的 `make typecheck-workers`，預設測試也不等於真實 Stable Diffusion 推論與完整 ML→DB E2E。

## 效能與維運的證據上限

| 本次 FE build 觀察 | 結果 |
|---|---:|
| 主 `index` JS | 647.58 kB；gzip 225.66 kB |
| ApexCharts 相關 chunk | 517.74／527.75 kB |
| PWA precache | 258 項、4,227.34 KiB |

build 有大於 500 kB chunk 與 caniuse-lite 過期提示。大型 chunk 已有接受決議，Vditor 進階 runtime 也排除於 precache；這些數字描述產物大小，不能直接推論首頁載入量、低階手機速度或 p95。依據：`FE:vite.config.ts:123`、`FE:docs/decisions/known-design-decisions.md` §16。

後端已有純推薦引擎的合成 benchmark 紀錄，但它不含 API、DB、真實併發與裝置，因此也不能代替正式容量量測；本輪沒有重跑該 benchmark。維護者已確認 benchmark 的 Ryzen 5 3600 是另一台測試機，正式機仍為 i3-2120，紀錄已對齊，不能直接套用測試機數字。見 [Food Recommendation 規劃的基準紀錄](planning/food-recommendation.md) 與 [正式機硬體紀錄](operations/server-hardware.md)。

維運比舊評價完整：部署前備份失敗會停止升版，Worker 失敗另行警告；Recovery set 有 DB、uploads、checksum 與既有隔離還原紀錄。仍需人工確認備份，DB／檔案為 best effort 時點，完整 production 的檔案權限、Nginx、token 輪替與啟動順序未一起驗證。手動品質 gate 與不設 RTO 都是既有契約，不列成本輪新增缺陷。[部署順序](../deploy/scripts/deploy.sh#L81)、[Recovery Contract](operations/backup-and-restore.md#recovery-contract)、[Restore Drill](operations/backup-and-restore.md#restore-drill)

伺服器恢復能力不包含尚未上傳的 Local-Only 資料；評價裝置資料保存時，要另外看使用者面對換機、清除瀏覽器資料與換帳號的體驗。

## 在目前需求下，何時值得再投入

本輪沒有確認需要重做的架構缺陷。下表是有條件的改進選項；沒有實際困擾時，可以繼續沿用既有設計。雙端計算支援離線用途、大型檔案仍可能有良好內聚性，兩者都不直接構成缺點。

| 優先方向 | 原因與可交付的證據 |
|---|---|
| 實際需要編輯器圖表行為時，處理 Vditor renderer 決策 | FE `current.md` 的既有產品問題仍保留；本次未確認其阻擋家人常用流程，不把它列為架構改善的先決條件 |
| 維持已建立的契約流程，沿修改熱點擴大 | API 變動時重生型別；雙端計算變動時更新共同案例。不要再把「首次引入 OpenAPI／golden data」當作尚未開始 |
| 常用操作出問題、或登入／儲存／SW 機制改變時，驗收受影響的真實流程 | 可先用自己和家人的裝置手動確認登入、離線重連或換帳號，再視重複成本決定是否自動化；不要求先導入 Playwright／Cypress 才算品質良好 |
| 真正發生修改困難時整理相關模組 | 大型 Insights／composable 是觀察位置；若改一項規則要同時理解很多無關內容，再整理該責任。目前沒有維護耗時或反覆漏改的證據，不以行數要求重構 |
| 維持文件與決議同步 | 本次已修正 FE README／CONTEXT、BE pending 上限及硬體說明，並確認過敏原繼續 Wiki 編輯；後續變更時同步核對權威文件 |
| 有可感知延遲或重複操作負擔時，再量測或簡化 | 以自己和家人的等待時間、失敗與操作步驟決定投入；沒有瓶頸時維持現況，不要求流量分析、留存或企業級效能目標 |

以上是評價建議，不另建立待辦清單，也不表示本輪已授權實作。Vditor 目前限制見 `FE:docs/code-review/current.md:11`、`FE:src/features/note/components/VditorEditor.vue:201`、`:217`。文件維護已依程式與測試修正可確定的落差；過敏原政策與硬體歧義經維護者確認後，分別寫回 [§80](decisions/known-design/nutrition.md#80-public-food-allergens-stay-wiki-editable-by-any-catalog-user-accepted) 與 [硬體紀錄](operations/server-hardware.md)，不再列為未結問題。

先前已接受的跨分頁 owner barrier、可及性延後、手動 gate、Worker maintainer-only 與不用 outbox，仍須按其適用前提解讀；本次不把它們重新包成必修架構清單。參照兩端 known-design、[Worker 決議](decisions/known-design/image-transform.md) 與 [同步決議](decisions/known-design/offline-sync.md)。

## 各面向重新評分

0～5 分描述已評範圍對目前需求的工程品質：5 代表控制與測試充分、未見實質缺口；4 代表穩健；3 必須有具體的實質弱點。信心與範圍另外列示；未實跑影響信心與結論範圍，不直接當作實作品質差，符合現有需求的接受取捨不扣分。`N/R` 表示證據不足。

| 面向 | 分數 | 信心 | 主要依據與限制 |
|---|---:|---|---|
| 技術選型與個人規模適配 | 4／5 | 中 | 工具有具體責任，單人需維護的面向也多 |
| 後端架構與 Domain | 4／5 | 中 | 相同邊界已承接多種規則與工作型態 |
| 前端架構 | 4／5 | 中 | composable／API／offline 有邊界，循環檢查通過；大 composable 有整理成本 |
| 安全與資料歸屬 | 4／5 | 中 | relationship、Module、owner 與鏡像換帳號有 assertions；未全面攻擊驗證 |
| 資料一致性與併發 | 4／5 | 中 | DB 真實競爭、匯入原子性、keyset 與回歸；仍有已接受的跨分頁窗口 |
| API 與跨端契約 | 4／5 | 中 | 本輪生成型別一致、Weight Trend 共同測資；仍部分手寫 |
| PWA 與離線工程 | 4／5 | 中 | push／pull／衝突／owner 有具體規則；實機未重驗 |
| 型別與靜態品質 | 4／5 | 中 | 兩端檢查通過；BE Pyright basic，生成型別不取代 runtime validation |
| 測試工程 | 4／5 | 中 | 真資源、負向、競爭與前端狀態測試；未驗所有 assertions／瀏覽器 |
| 外部整合與故障恢復 | 4／5 | 中 | 有補償、reclaim、timeout，非核心 Job 的失敗語意有契約；未實跑的外部故障與模型推論是證據限制 |
| 部署與可重建性 | 4／5 | 中 | 既有部署基礎加上升版前備份；本輪未真實 deploy |
| 備份與恢復工程 | 4／5 | 中 | 有契約與隔離還原紀錄；完整 production 切換仍有證據缺口 |
| 文件與維護成本 | 4／5 | 中 | 權威文件、取捨與生成／共用測資流程已建立，已確認落差已修正；未證明手動更新或大型模組造成不可承受成本，保留為條件式觀察 |
| UI 狀態與互動結構 | 4／5 | 中 | 新功能有 stale response、重試、錯誤與回退 assertions |
| 視覺／手機／無障礙 | `N/R` | 低 | 本輪沒有實際裝置與輔助科技驗收 |
| 全域持久化／效能與容量 | `N/R` | 低 | 未全審歷史遷移、query plan 或正式負載；build／純引擎 benchmark 不足替代 |
| 產品吸引力與長期使用成效 | `N/R` | 低 | 沒有本輪使用頻率、留存或使用者回饋證據 |

### 綜合分數如何計算

**全端作品綜合評分：80／100，信心中；本次評價已完成。** 上表 14 個已評面向等權，各占已評總分的 1／14；分項合計 56／70，以 `56 ÷ 70 × 100 = 80` 換算。三個 `N/R` 項目排除於分母；14／17 只是計分項目數，並非程式碼審查覆蓋率。

這是後端、前端、契約、互動、測試與維護成本混合的作品分數；與後端文件使用的加權模型不同，兩者不再合併平均。五級量尺很粗，4／5 的穩健直接換算成 80；它不能解讀為還有 20% 程式不好，也沒有把大團隊的成熟度設成滿分前提。外部整合的未驗證範圍、尚未證明的維護負擔，不再作為 3／5 的降評理由。

它不代表所有功能、實際容量或正式發版安全已獲認證，不套用全面稽核的 A～F 發版等級。本輪沒有新增確認的 High／Medium finding；前端既有產品決策仍依其 `current.md` 追蹤。

### 未評範圍與本輪完成條件

| 未評項目 | 原因 | 本次如何處理 |
|---|---|---|
| 視覺／手機／無障礙 | 本輪未操作真實瀏覽器、手機或輔助科技；jsdom 無法代替 | 排除計分；有裝置驗收需求時再另訂範圍 |
| 全域持久化／效能與容量 | 未逐份驗所有歷史資料遷移，未跑代表性負載／query plan | 排除計分；已有 schema 與局部 benchmark 證據仍保留 |
| 產品吸引力與長期使用成效 | 需要真實使用頻率、留存或回饋，不能只看 repository 判斷 | 排除計分；不要求先蒐集這些資料才能完成工程評價 |

**未評項目可以略過本輪評價，保留限制即可。** 這些大多是「此次沒有執行」或「需要額外裝置／資料／操作範圍」，不是專案無法稽核。本輪完成條件是核對既定範圍、記錄證據、修正已確認文件落差並交付評價；沒有把完整安全、正式壓測或全場景還原設定為完成前提。

## 對開發能力與下一階段的看法

以目前個人／家用需求，這是一套架構合理、程式責任清楚且有實際測試厚度的系統；本輪沒有確認一項需要全面改造的架構短板。進步可以是讓自己與家人完成一個操作更方便、讓下次修改少一個容易忘記的規則，或在換主機時仍能保住資料，不必增加部署或抽象層。

這份作品能支持「可獨立完成有狀態、有權限、有失敗處理的複雜全端功能」的判斷。尤其是你已開始用共同契約與真實競爭測試，縮小自己必須靠記憶維持的假設，這比再增加功能清單更有長期價值。

若要展示，我會選三個完整故事：**Coaching 的同意與撤權、Finance 的併發守恆、離線同步從漏列到 keyset 與共同回歸的演進**。再以 Catalog Import／Recommendation 說明資料語意與運算邊界，以 Worker 說明非同步與補償。

repository 尚不足以證明多人協作、正式事故處理或大規模容量規劃，也不適合單憑這些產物判定職級。下一階段最好的進步，是讓常用流程更容易被驗證、讓跨端規則更容易一起修改，並守住個人規模下已明確接受的承諾。
