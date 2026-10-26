# Fatkai API 專案評價

評價日期：2026-10-23

評價基準：`dev`／`21bdd281b36bddd57a54498077e20e0ec3159c03`，v0.35.0；起始工作樹乾淨。

評價背景：個人開發、自學練習、實際自用。本次取代 2026-09-22 的評價；舊結論與修復歷程由 Git 查閱。全端整合觀察另見 [全端評價](fullstack-project-evaluation.md)。

**本次作品評價已完成；已評範圍的後端綜合分數為 80／100，信心中。** 此為粗略的工程評價摘要；計分方式與未評範圍見文末。

評價以單一維護者、自有家用伺服器、少量本人與家人使用為前提；目標是需求適配、資料正確、操作可理解與維護負擔可承受。手動發版、單機部署、不設 RTO，以及非核心 Job 可失敗重試，依既有契約評價；不因沒有大團隊或商用可用性機制而扣分。

## 整體判斷

**這個後端已具備穩定的架構骨架，而且新增的複雜需求有沿著既有邊界落地。最明顯的進步，是從個人紀錄的 CRUD，走到關係授權、批次匯入、組合推薦與背景工作，仍能說清楚資料歸誰、何時提交、失敗後保留什麼。**

Finance、Fork／Snapshot 仍是作品的強項；Coaching、Catalog Import 與 Image Transform 則證明這套分層能承接不同工作型態。測試也已補到 DateInvite 完整生命週期、真實多連線競爭與 schema／migration 一致性，舊評價「新功能主要靠 mock」已不適合描述現況。

目前最需要管理的是**持續演進的成本**：同時存在資料庫交易、裝置同步、背景訊息與檔案補償，各自有不同的不變量；文件與跨端計算也要跟上。現有 Feature-Oriented Architecture 適合目前的個人維護規模，沒有足夠證據支持為了架構形式而全面重寫或拆成更多服務。

本輪未新增確認的程式缺陷。這個結論只涵蓋下列抽查與檢查，並非全程式碼或正式環境的安全認證。

## 本次怎麼評價

由主 agent 統整，三個 agent 分別檢查後端領域／架構、前端／跨端行為、測試／維運；主 agent 再核對代表性原始碼、assertions 與產物。這是目前作品的重新評價，沒有另開修復或重構工作。

已讀 `CONTEXT.md`、14 份 ADR、相關 known-design 與兩份舊評價。主要後端抽查包括：Module guard、Finance 寫入與競爭、Coaching 分享與課表生命週期、Catalog Import、Food Recommendation／Recommendation Blocklist、Image Transform，以及 DateInvite、共用同步查詢、測試 harness 和部署恢復流程。

| 盤點項目 | 本次規模 | 解讀 |
|---|---:|---|
| `app/features/` 的 feature | 14 個 | 含 Infrastructure Feature，數量本身不代表品質 |
| `app/` Python | 574 檔、48,619 行 | 含註解、空行與 `__init__.py` |
| `tests/` Python | 278 檔、2,382 個 `test_` 函式 | AST 函式數，並非參數化展開後案例數 |
| Integration 測試檔 | 87 個 `test_*.py`，其中 API 59 檔 | 實際保障仍要看 assertion 與執行環境 |
| Alembic migration | 53 份 | 未逐份驗證所有舊資料的升降版 |

本次驗證：

| 命令 | 結果與範圍 |
|---|---|
| `uv run ruff check .` | 通過，未使用自動修正 |
| `make typecheck` | 0 errors、0 warnings；涵蓋 `app` 與全部 `tests`，目前 Pyright 為 `basic` |
| `make test` | **3,071 passed、1 skipped、3 warnings，324.35 秒** |
| `make openapi-export out=…` | 成功匯出到暫存目錄；用前端現有 openapi-typescript 7.13.0 重生後，與版控型別逐行一致 |
| `make weight-trend-golden out=…` | 11 組本次後端輸出，與前端 fixture 解析後完全一致 |
| `make typecheck-workers` | 未執行；本機未安裝 image-toon 重依賴群組，本輪沒有安裝套件 |
| Coverage／正式部署／還原／壓測 | 本輪未執行，不沿用舊數字作為本次量測 |

uv 初次執行被沙箱的快取寫入限制擋住，依工具權限流程重跑後才取得有效結果；初次失敗不算程式或測試失敗。

唯一 skip 是缺真實 Pillow 的 `tests/workers/test_image_toon_pipeline.py`，以 module 計一次，該檔兩個測試函式未執行。3 個 warnings 為 Starlette／HTTPX 棄用提示一次、Redis `setex` 棄用提示兩次；不是測試失敗。

## 相較舊評價，哪些判斷已經改變

| 舊評價的重點 | 本次確認的現況 |
|---|---|
| DateInvite 缺少完整跨層生命週期 | 已有建立、回覆、定案、RSVP、刪除與拒絕後狀態的 API integration，另有真實鎖競爭測試 |
| M-EVAL-01：刪除後舊 Guest token 仍可使用 | 已有所有 Guest 入口回 404、歷史回覆不被改動的回歸保障，不再列為現況缺陷 |
| Finance 的真實併發證據有限 | 現有獨立 Session 測試驗證 UUID 重送只套用一次、反向轉帳不死結、關帳與轉帳總額守恆 |
| 備份只有手冊、尚待首次隔離還原 | 已有維護者回報的本機隔離還原紀錄；部署腳本也新增升版前備份關卡。完整 production 切換仍未全驗 |
| 建議補 CI 測試 job、設定／量測 RTO | CI 測試 job 已於 2026-10-23 補上（PR 與部署前皆執行，見 known-design §48）；RTO 仍採不設定的決議，本評價不列為必做項目 |
| Domain 主要是個人紀錄與帳務 | 已增加 Coaching、Catalog Import、Food Recommendation、Recommendation Blocklist 與 Image Transform |

DateInvite 證據見 [刪除撤銷測試](../tests/integration/api/test_date_invite_api_integration.py#L46)、[完整生命週期](../tests/integration/api/test_date_invite_api_integration.py#L157)、[真實鎖等待](../tests/integration/api/test_date_invite_api_integration.py#L458)；Finance 見 [多連線測試](../tests/integration/test_finance_concurrency_integration.py#L145)。恢復範圍依 [Restore Drill](operations/backup-and-restore.md#restore-drill)，發版 gate 依 [known-design §48](decisions/known-design/operations.md#48-release-gate-local-manual-gate-plus-a-ci-test-job)。

## 現在最有工程價值的地方

### 1. Domain 模型能承接規則，而不只保存欄位

Fork／Snapshot 把公開目錄的後續編輯與歷史紀錄分開；Finance 把父 Account 自有餘額與家族合計分開。這些設計仍有價值，因為它們定義了使用者預期不能被悄悄改變的事實。依據：[ADR-0002](adr/0002-fork-on-log-diet-food-snapshot.md)、[ADR-0005](adr/0005-finance-account-hierarchy.md)。

新加入的 Catalog Import 也延續這個方向：Brand、Food Vendor、Food Category 與 Vendor Product Code 各有責任，重新匯入不靠易變的名稱辨識商品。Use Case 先一次載入 context、規劃全部項目，試跑不寫入，正式匯入任一預檢失敗則整批拒絕，最後只 commit 一次。這讓「批次」有明確的成功與失敗語意。依據：[ADR-0012](adr/0012-food-vendor-category-and-catalog-import.md)、[匯入入口](../app/features/nutrition/use_cases/import_food_catalog.py#L36)、[整批不寫入 assertion](../tests/integration/api/test_admin_food_import_api_integration.py#L129)。

### 2. 授權已從 owner CRUD 發展到明確的分享關係

Module 的個人授權與全域維護開關已分開：先驗 JWT claim，再檢查 availability；未持有 Module 的人仍回 403，不會因維護狀態多得到資訊。這是能力授權與運行狀態的清楚分工。依據：[guard](../app/api/dependencies/guards/permissions.py#L14)、[ADR-0010](adr/0010-global-module-kill-switch-in-redis.md)。

Coaching 更能展示授權思考。Coach 讀取 Workout Log 時，依序驗自己的 Modules、有效且方向正確的 Coaching Relationship、Trainee 是否仍可分享，最後只使用 relationship 裡的 `trainee_user_id` 查詢。Admin 跳過 Module 檢查，也不會因此取得別人的分享關係。依據：[讀取與授權](../app/use_cases/coaching/trainee_workout_logs.py#L33)、[owner-scoped relationship 查詢](../app/features/coaching/repositories/coaching_relationship_repo.py#L22)、[ADR-0011](adr/0011-coaching-relationship-authorization.md)。

測試驗證了他人紀錄 404、解除關係後 404、Coach 撤權後關係仍保留但讀取 403、Trainee 撤權後停止分享。這些是產品規則落在 API 的證據。見 [Coaching 授權測試](../tests/integration/api/test_coaching_workout_logs_api_integration.py#L95)。

### 3. 測試開始直接證明「交錯發生時仍然正確」

Finance 的多連線測試會真正打開獨立 Session，並驗證 Transaction 筆數和最後餘額；DateInvite 甚至用 `pg_blocking_pids` 確認對方確實等待資料庫鎖，再檢查刪除與 Guest 寫入的兩種先後順序。這比只用 mock 確認呼叫了 `with_for_update()` 更有說服力。依據：[Finance 競爭](../tests/integration/test_finance_concurrency_integration.py#L145)、[DateInvite 競爭](../tests/integration/api/test_date_invite_api_integration.py#L474)、[阻塞確認](../tests/integration/api/test_date_invite_api_integration.py#L494)。

保障也延伸到結構：除了從空 schema 跑 Alembic，還比對 ORM 與實際 schema 的欄位、限制、索引，並用故意製造 drift 的案例驗證比對器真的會失敗。路由矩陣則列舉 OpenAPI，檢查匿名請求與一般 User 的 Admin 存取。依據：[schema 比對](../tests/integration/test_schema_matches_models.py#L162)、[drift probe](../tests/integration/test_alembic_compare_metadata_integration.py#L64)、[路由矩陣](../tests/integration/api/test_route_auth_matrix_api_integration.py#L76)。

這些局部證據支持「關鍵不變量有被保護」，不能擴張成所有競態、所有歷史 migration 或所有安全入口都已證明。

### 4. 運算、I/O 與持久化有不同的處理方式

Food Recommendation 不必知道 DietLog 與 MealType；呼叫端送 Nutrient Range 與 Bundle Template。Use Case 先把 ORM 轉成純值，再用 `asyncio.to_thread` 執行 solver，thread 不接觸 `AsyncSession`；Template 與 Pool 共用 deadline，超出預算有 warnings。Recommendation Blocklist 則是獨立寫入路徑，只影響自己的推薦。依據：[Recommendation 協調](../app/features/nutrition/use_cases/recommend_food.py#L60)、[共用 deadline](../app/features/nutrition/use_cases/recommend_food.py#L110)、[Blocklist 隔離測試](../tests/integration/api/test_food_recommendation_blocklist_api_integration.py#L55)。

這是一個有用途的純運算邊界：現在可替換求解方法，也不必把資料庫行為帶進演算法測試。它是有 seed 與剪枝的組合求解；本次評價不把功能名稱等同機器學習能力。

Image Transform 則把重依賴放在獨立 Worker，API 保存資料庫權威。建立時先鎖同一 User 的建立流程、保存 Generation Params Snapshot，提交 Job 與檔案後才 enqueue；結果回寫會鎖 Job 並拒絕終態重套。依據：[建立順序](../app/features/image_transform/services/image_transform_service.py#L154)、[結果回寫](../app/features/image_transform/services/image_transform_service.py#L106)、[ADR-0008](adr/0008-background-workers-via-redis-streams.md)、[ADR-0009](adr/0009-image-transform-styles-in-database.md)。

這兩種能力展示出：你有按工作性質選擇執行邊界，而非把每件事都塞進 request 或一律搬進佇列。

### 5. 部署已有保護資料的具體順序

`deploy.sh` 在新版服務啟動、Alembic upgrade 前先備份；既有備份容器停擺或備份失敗會中止部署。Worker 部署失敗則有獨立警告，不拖垮核心 API。依據：[部署前備份](../deploy/scripts/deploy.sh#L32)、[實際順序](../deploy/scripts/deploy.sh#L81)。

Recovery set 包含 DB、uploads 與最後上傳的 checksum manifest。現有還原紀錄值得計入成熟度，但它是既有維護者紀錄，本輪沒有重新還原；完整 production 的 owner／mode、Nginx、token 輪替與啟動順序仍未一起驗證。RPO 24 小時有排程成功前提，`last_success` 仍需人工確認；RTO 不設目標是已接受契約。依據：[Recovery Contract](operations/backup-and-restore.md#recovery-contract)、[還原限制](operations/backup-and-restore.md#restore-drill)。

## 在目前需求下，何時值得再改善

**本輪沒有確認需要重做的架構缺陷，也沒有證據顯示所有大型檔案都已造成修改困難。** 下列方向依實際需求啟動；若日常使用穩定、改功能也順手，可以繼續沿用現有架構。

### 1. 把跨端契約流程維持住，再沿實際修改擴大

這已不是從零建立契約的階段。本次重新生成的 OpenAPI 型別與前端版控檔一致，Weight Trend 的 11 組後端輸出也與前端 fixture 相同；但生成型別只被部分 DTO 採用，其餘手寫契約與 Energy Balance 等雙端計算仍需同步維護。

下一次改 API 或計算規則時，把生成／比對當成同一項修改的交付內容，比先換框架或增加抽象更有用。Weight Trend 的規則、精度與 fixture 更新責任已有 [known-design §77](decisions/known-design/health.md#77-weight-trend-is-computed-twice-backend-is-authoritative-the-pwa-re-implements-it)；不能把這 11 組案例解讀成所有營養公式已驗證。

### 2. 沿修改原因整理熱點，不用行數決定重寫

本次盤點的 Insights 1,409 行、FoodItem Repository 757 行、Recommendation engine 546 行，只能指出值得觀察的修改熱點；本輪沒有量測維護耗時或證明其內聚性失當。Insights 已有短的 `execute()` 與中介資料結構，Recommendation 也已有純值邊界，不以行數本身扣分。

若下次改日期展開、體重推估、候選條件或求解策略時，確實需要同時理解大量無關流程，或容易漏改相依規則，再沿該責任整理 Feature／Use Case 內部模組。保留 API 與行為測試，並檢查同類修改是否更容易完成；沒有這類困擾時可維持現況。依據：[Insights 入口](../app/use_cases/insights/get_energy_balance_insights.py#L180)、[Recommendation 邊界](../app/features/nutrition/use_cases/recommend_food.py#L110)。

Pyright `basic` 與共用 Repository 中的 `Any` 也仍是保障邊界；在實際修改的 DTO／query 邊界收斂型別，會比一次提高設定再大量壓制錯誤更實用。依據：[設定](../pyproject.toml#L62)、[共用查詢回傳](../app/shared/base_repository.py#L114)。

### 3. 用量測回答容量，用故障案例回答可靠性

Recommendation 有運算節點與 deadline 上限，不等於候選資料的載入成本也已量測；非同步 I/O、loader 與資料庫 timeout 也不能直接換算成服務容量。本輪沒有 p95、EXPLAIN、實際多使用者負載或模型推論時間，這些面向保持未評。

既有 [Food Recommendation 純引擎 benchmark](planning/food-recommendation.md) 已有合成資料的局部量測，值得保留為演算法比較依據；本輪未重跑，也不把它當成 API／DB／正式負載證據。

只有自己或家人遇到可感知的等待、逾時或失敗時，再量那條路徑的資料量、查詢數與延遲，或補對應故障案例。若只是學習興趣，也可自選一個實驗；兩者都不是本專案必須達成的容量認證。預設測試環境的 Worker 測試不能替代實際模型推論；真 Redis reclaim 測試也不能單獨證明整個 ML→檔案→DB 流程，這些是證據邊界。

### 4. 文件需要跟隨已改變的前提

本次已核對並修正文件落差：known-design §53 更新為 per-user advisory lock 保護 pending 計數與建立；前端 README 對齊六個 Feature 的部分生成型別，CONTEXT 釐清推薦查詢唯讀、Selection 經確認後可另行建立 DietLog。這些是實作與既有測試已能確定的現況，沒有因此改動程式。依據：[Job 建立流程](../app/features/image_transform/services/image_transform_service.py#L158)、[更新後的 §53](decisions/known-design/image-transform.md#53-image-transform-enqueues-after-commit-and-relies-on-a-timeout-sweep-instead-of-an-outbox)。

Public FoodItem 的過敏原政策則已於 2026-10-23 與維護者重評：推薦上線後繼續維持 Wiki 編輯，保留小規模可信 User 的前提；User 範圍改變或實際發現錯誤資料時再重評。排除 `NULL` 不會自動保證來源值正確，此邊界已寫回 [known-design §80](decisions/known-design/nutrition.md#80-public-food-allergens-stay-wiki-editable-by-any-catalog-user-accepted)。另已確認正式機仍為 i3-2120，Ryzen 是另一台 benchmark 測試機，相關紀錄已對齊。

後續文件維護應先對照原始碼、測試與既有決議；能確定的現況直接更新，產品政策或環境現況有歧義時再由維護者裁定。已修正的落差不繼續列為未結問題。

## 目前哪些取捨仍合理

| 選擇 | 評價與重新檢查的前提 |
|---|---|
| Feature-Oriented Architecture 的模組化單體 | 適合目前交易與單人部署；有獨立部署或團隊分工需求再評估 |
| 手動發版品質 gate | 已明確接受；本次檢查通過不能替其他發版補背書 |
| 不設 RTO、人工確認備份 | 適合已接受的個人維運承諾；備份格式、掛載或拓撲改變時應核對可還原性 |
| Image Transform commit 後 enqueue、逾時掃描而不做 outbox | 接受少量 Job 的丟失派送以 timeout 顯現；代價上升或需要保證投遞時再評估 |
| Worker 與核心服務共用網路 | 只在 `IMAGE_TOON` 維持 maintainer-only 的前提下接受；開放其他 User 前依決議重評 |
| Note 尚無離線 create 冪等 | 是現有支援範圍，開放該功能前再補齊；不能把其他同步表的保障套用到 Note |

依據：[operations](decisions/known-design/operations.md)、[Image Transform §53／§83](decisions/known-design/image-transform.md)、[離線同步 §17](decisions/known-design/offline-sync.md)。這些前提有記錄，比把每個未採用的機制都當作缺陷更有助於維護。

## 重新評分與信心

0～5 分描述已評範圍對目前需求的工程品質：5 代表控制與測試充分、未見實質缺口；4 代表穩健；3 必須有具體的實質弱點。信心與範圍另外列示，未實跑不直接視為實作差，已接受且符合使用情境的取捨不當作缺陷。`N/R` 表示證據不足。

| 面向 | 分數 | 信心 | 主要證據與邊界 |
|---|---:|---|---|
| 領域正確性 `BE-01` | 4／5 | 中 | Finance、Coaching、Import、DateInvite 的規則與負向 assertions；未逐功能全審 |
| 權限與隱私 `BE-02` | 4／5 | 中 | Cookie／Module／relationship／owner 邊界與路由矩陣；未完整滲透測試 |
| 資料一致性與併發 `BE-03` | 4／5 | 中 | Finance／DateInvite 真實多連線、Import 原子性、Job 終態；未驗所有故障交錯 |
| API 與契約 `BE-04` | 4／5 | 中 | 生成型別本輪一致、同步 keyset、Snapshot／版本；仍有手寫與雙端規則 |
| 持久化與效能 `BE-05`／`BE-07` | `N/R` | 低（全域） | schema drift 防線有證據；所有歷史遷移、query plan 與容量未審完 |
| 外部整合可靠性 `BE-06` | 4／5 | 中 | 有 Streams 恢復、檔案補償與 timeout，符合可失敗重試的非核心 Job 契約；未實跑的故障／推論保留為證據限制 |
| 架構與型別 `BE-08` | 4／5 | 中 | 新能力沿既有責任邊界落地，靜態檢查通過；熱點大小與型別仍有成本 |
| 測試保障 `BE-09` | 4／5 | 中 | 已讀負向、跨層與真實資源 assertions；執行數量不能代表所有風險已覆蓋 |
| 維運與恢復 `BE-10` | 4／5 | 中 | 部署前備份、恢復契約、既有隔離還原紀錄；本輪未操作正式環境 |

### 綜合分數如何計算

**後端作品綜合評分：80／100，信心中；本次評價已完成。** 採上表已評面向的加權平均，再換算百分制。權重依序為領域 15、權限 15、一致性 15、API 10、外部整合 10、架構 10、測試 10、維運 5；已評權重合計 90，未評的持久化／效能權重 10 排除於分母。

計算為 `Σ(權重 × 分項分數) ÷ (5 × 已評權重總和) × 100`，即 `360 ÷ 450 × 100 = 80`。權重的 90／100 只表示計分配比，不表示已讀完 90% 程式。此五級量尺很粗，80 表示已評項目為穩健，不能解讀為剩下 20% 程式不好，或還欠一套企業級架構。外部整合沒有已確認的實質弱點，不以未實跑為由降為 3／5。

此分數用於個人作品的工程評價，沒有將未評項目估成已通過，也不作為正式發版／安全／容量認證；不套用全面稽核的 A～F 發版等級。本輪沒有新增確認的 High／Medium finding。

### 未評的是哪些項目，可以略過嗎

| 範圍 | 本輪做到哪裡 | 進一步驗證需要什麼 |
|---|---|---|
| 所有歷史 migration／舊資料轉換 | 空 schema 升版、模型與資料庫比對有實測；未逐份重建所有舊資料狀態 | 可另做有界的舊版資料升級／回退檢查，並非無法讀取原始碼 |
| 正式效能與容量 | 有查詢／資源上限與另一台測試機的純引擎 benchmark | 需要代表性資料量、負載與延遲／查詢計畫；程式碼和 build 大小不能代測 |
| 真實外部故障與模型推論 | 已驗部分 timeout、補償及 Redis 恢復；Worker pipeline 因缺 Pillow 跳過 | 需要對應環境／依賴與故障情境；本次未安裝重依賴或操作外部服務 |
| 完整 production 還原 | 有既有本機隔離紀錄，未重跑正式切換 | 需要隔離或正式操作範圍、資料與切換驗證；本輪未執行 |

**這些項目可排除於本次作品評價，保留 `N/R` 與限制即可；不影響本輪完成。** 若要回答容量上限、某次舊資料遷移或正式切換是否安全，再針對該問題另訂驗證範圍，不需要追求「所有可能情境都稽核完」才給作品分數。

## 對個人／家用專案有實際價值的進步

| 實際觸發條件 | 值得做的改善 | 成功的判斷 |
|---|---|---|
| 改一條線上／離線計算規則時容易漏改另一端 | 對該規則補共同輸入／輸出案例，沿用 Weight Trend 的方式 | 改其中一端時能直接看出行為差異，不要求全部搬成共享套件 |
| 改一個功能經常需要理解或修改無關流程 | 只整理造成困擾的責任與介面，保留既有分層 | 同類修改更直接，測試保護結果，不以拆出更多檔案為成果 |
| 自己或家人真的遇到同步重試、錯誤或難用的操作 | 先重現完整工作流，再修正並保護那個案例 | 該使用情境改善；不要求為少數使用者建立完整自動化平台 |
| 更換 DB／uploads／主機或變更備份格式 | 沿既有手冊驗證受影響部分的可還原性 | 自己的資料仍救得回來，不新增 RTO 或多機可用性承諾 |

架構本身也可以是已完成的成果。沒有上述需求時，繼續使用與開發真正需要的功能合理；另做壓測、CI 平台或新的部署方式可作學習選題，不能當成目前架構不好的證據。資料正確、權限與避免無聲遺失仍是現有功能必須守住的要求。

## 對這份自學作品的評價

這份作品已能具體展示：從需求推導不變量、把授權與資料歸屬寫進查詢、選擇交易與背景工作的邊界，再用有狀態的測試驗證失敗後結果。這些能力比功能數、程式行數或套件清單更值得展示。

我會選 **Finance 的併發守恆、Coaching 的分享撤銷、Catalog Import 的整批規劃、Image Transform 的跨資源生命週期** 作為目前最有說服力的四個故事。把需求、取捨、失敗案例與測試證據說清楚，就能呈現實作深度；repository 本身仍不足以推定職級、多人協作表現或大規模營運能力。

接下來不必以新增更多功能當成唯一進步指標。維持契約同步、處理一個常改的複雜區塊、量測一條常用路徑，都能讓這套已經有內容的系統更容易長期維護。本文件是評價快照，建議不自動變成實作待辦；未結程式審查仍以 [current.md](code-review/current.md) 為準。
