# 後端版本演進紀錄（v0.1.0 → v0.33.0）

> 這份文件是把 `fatkai-api` 這個 private repo 裡，從第一版到目前最新版的所有 release commit 訊息，重新整理成一篇適合公開分享的開發歷程文章。內容以「這個版本做了什麼、為什麼做」為主軸，技術名詞盡量保留（方便同好對照），但拿掉了純內部工程細節（例如個別 migration revision id、逐條 finding 編號）。
>
> 這是後端部分，會跟前端（`williamkai-vue-frontend`）的版本歷程整併，變成完整的全端開發紀錄。

## 這個專案是什麼

**Kai Studio** 是一個個人開發的全端 Web App，把飲食紀錄、健身紀錄、身體數據、記帳理財、Markdown 筆記、人生目標追蹤、約會邀請整合在一起。後端 **fatkai-api** 是用 FastAPI（Python）+ PostgreSQL（SQLAlchemy 2.0 async / asyncpg）+ Redis 打造的個人健康與生活紀錄後端，採 Feature-Oriented Architecture（依業務功能切模組，各自管理自己的 Model、Repository、Service），從 2026 年 3 月的第一版部署，一路演進到現在支援 Cookie-only Session 認證、Decimal 精度金融級運算、PWA 離線同步全模組收斂、Redis Pub/Sub 跨 worker 即時推播、免登入訪客互動（約會邀請）的版本，並持續以固定節奏的全站深度審查維持程式碼品質。

以下依版號從舊到新整理，每個版本都附上發版日期與該版的重點摘要。

---

## 開發階段總覽

在 47 個版本裡，大致可以分成幾個階段：


| 階段                           | 版本範圍           | 這個階段在做什麼                                                                                                                                            |
| ------------------------------ | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 起步期                         | v0.1.0 – v0.4.0   | 初版部署、Cloudflare Turnstile／Redis 限流、事務邊界重構、雙模認證雛形、Feature 分層架構定型                                                                |
| 認證深化與功能擴張             | v0.5.0 – v0.6.0   | Google OAuth 2.0、JTI 黑名單登出、權限即時生效（Permission Reauth）、飲食分析 API、熱量平衡 Insights、公開筆記                                              |
| 記帳理財上線                   | v0.7.0 – v0.8.2   | Finance 模組完整後端上線、PostgreSQL 定時備份上雲                                                                                                           |
| 數值精度與架構強化             | v0.9.0 – v0.11.0  | 全面 Decimal 精度管線、SQLAlchemy`lazy="raise"` 顯式載入架構、UUID 原生型別、第一輪 Code Review 結案、使用者偏好 JSONB                                      |
| Finance 深化與 Use Case 分層   | v0.12.0 – v0.13.0 | 帳戶父子階層、目標必綁帳戶、跨 feature 業務編排上移至 Use Case 層                                                                                           |
| 安全性與資料一致性總體修正     | v0.14.0 – v0.15.1 | Cookie-only Session、權限 epoch 同步、公開目錄與 Fork 生命週期、備份還原能力、第二輪 Code Review、login timing side-channel 等安全修補                      |
| PWA 離線同步後端收斂           | v0.16.0 – v0.16.2 | 全業務模組補上`/sync` 增量端點、建立即分支（Fork-on-Create）覆寫、Finance 同步檢查點細顆粒化                                                                |
| 即時互動與推播基礎設施         | v0.17.0 – v0.18.1 | 新增 Redis Pub/Sub 跨 worker 即時推播基礎設施、聊天室、公開筆記留言、管理員批量授權、Web Push 離線通知，並完成兩輪全 codebase 深度審查與跨專案發版前 review |
| 小步快跑：新功能與例行審查收斂 | v0.19.0 – v0.22.1 | 人生計算器（目標追蹤）、Admin 測試信件工具、動作／食物代表圖片開放上傳、筆記標籤快篩偏好，並穿插多輪固定節奏的全站／全端深度審查修復                        |
| 約會邀請與筆記治理             | v0.23.0 – v0.25.0 | 新增約會邀請（date_invite）免登入訪客互動功能、Admin 素材庫上傳、公開筆記改為 Admin 審核制並補上直接下架能力，並轉為每次發版前跨端 code review 的常態品質把關節奏  |
| 背景 Worker 與深度審查收尾     | v0.25.1 – v0.28.0 | 圖片轉換背景 Worker（Redis Streams）與 SD 模型、風格改由後台管理、全專案深度審查缺陷全數收斂、Redis 權限隔離、發版 tag 驗證與 Postgres volume 修正 |
| 內容目錄、健身指導與食物廠商   | v0.29.0 – v0.33.0 | 公開導覽文章端點、圖片轉換紀錄刪除與 50 MB 上限、食物庫／動作庫搜尋範圍與相關度排序、教練與學員健身指導、體重趨勢分析、食物廠商／分類／過敏原與管理員商品匯入 |

---

## v0.1.0 — 初版部署（2026-03-22）

第一版上線部署，是整個後端服務的起點。

## v0.2.0 — 安全防護、飲食儀表板與事務邊界重構（2026-04-06）

- **安全性與防護**：整合 Cloudflare Turnstile，並實作 Redis 滑動視窗 API 限流機制，精準解析客戶端 IP
- **飲食與身體數據**：新增單日飲食儀表板（Daily Dashboard）聚合 API，支援個人化三大營養素比例設定；新增取得最新身體數據紀錄 API
- **認證與授權**：導入 Redis 優化 Email 驗證流程（暫存註冊資料），為後續 JWT 黑名單機制鋪路
- **事務管理邊界重構**：把資料庫 `commit` 職責從 Dependency 轉移至 Service 層，解決非同步請求引發的競態條件與讀到舊資料的問題
- **認證結構升級**：重構 `TokenUser`，JWT Payload 直接解析 `user_id`，移除每次請求都要查 DB 換 UUID 的效能瓶頸。(其實也沒有效能瓶頸，就是覺得個人專案這樣少一次查表後續邏輯都直接不用再用uuid換id，id露出就露出吧)
- 全面導入強型別泛型分頁結構（`PaginationResult`、`PageData[T]`）
- 修正 ORM 懶載入導致的 `MissingGreenlet` 錯誤，改用顯式關聯查詢；修復檔案路徑解析的路徑穿越（Path Traversal）漏洞

## v0.3.0 — 雙模認證整合、全面測試補齊與時區校正（2026-04-19）

- 導入雙模認證 `OAuth2DualBearer`：同時支援原生 App 的 Authorization Header 與 Web 端的 HttpOnly Cookie
- 新增 `sql_local_date.py`：利用 PostgreSQL `timezone` 將 `timestamptz` 強制轉換為台北曆日，徹底解決飲食與訓練紀錄的跨日誤判
- 測試覆蓋率大躍進：新增超過 5000 行測試程式碼，全面補齊核心 Service 的單元測試與整合測試
- 專案環境鎖定 Python >= 3.14

## v0.4.0 — 架構重構、Bug 修復與文件全面更新（2026-05-02）

- 引入 `use_cases/health/` 層，消除 `BodyMetricService` 跨 feature 依賴；建立 Feature 分類規則（Business / Infrastructure / Platform / Use Case 協調層）
- 修正 `WorkoutSessionRead` 統計欄位永遠回傳 null 的問題，改用 Pydantic v2 `@computed_field` 即時計算
- Email 驗證 username race condition 加上三層防護（Redis pending key、DB 重複查詢、`IntegrityError` 轉 409 安全網）
- CI/CD 觸發條件從 push main 改為 push tag `v*.*.*`，Docker image 補上 semver tag，新增部署成功後自動回流 dev 的 job

## v0.5.0 — Google OAuth、JTI 黑名單、權限即時生效與模組初始化（2026-05-13）

- 實作 Google OAuth 2.0 登入，導入 PKCE 安全驗證與第三方帳號自動綁定
- 實作基於 JTI 的權杖黑名單，重構登出邏輯，支援 Access/Refresh Token 精確撤銷
- 實作基於 Redis 的 **Permission Reauth**：管理員變更權限後，強制使用者換證才能拿到新權限
- 實作系統模組初始化與新使用者預設權限自動分配

## v0.5.1 — 修正舊版 Token 缺少 jti 導致 KeyError（2026-05-13）

v0.5.0 上線後的緊急修正：舊版本簽發、尚未過期的 Token 沒有 `jti` 欄位，導致黑名單檢查時直接拋 KeyError。

## v0.5.2 — 擴展使用者資訊與註冊驗證後自動建立 UserProfile（2026-05-14）

- User 模型新增 `gender`、`purpose`，經 profile 關聯代理以利序列化
- Email 驗證成功後自動初始化 `UserProfile`，避免前端拿到空的個人資料

## v0.5.3 — 新增飲食分析 API 與區間彙總（2026-05-17）

新增 `GET /analytics`：每日明細、區間平均、按月彙總（上限 365 曆日）。Repository 抽出共用每日聚合 SQL，營養加總改為 DB 端四捨五入，422 驗證錯誤格式統一。

## v0.6.0 — 熱量平衡綜合分析、筆記公開 API 與目標體重（2026-05-19）

- 新增 `GET /v1/insights/energy-balance`：整合身體數據 LOCF 目標熱量、飲食日加總與缺日補值，計算逐日熱量差、體重推估、目標進度與 verdict
- 個人化 TDEE 校正（`tdee_calibration`），高信心時提供 `calibrated_target_kcal`
- `user_profiles` 新增 `target_weight_kg`
- `notes` 新增 `visibility`（private/public），新增免登入的 `GET /v1/notes/public/` 列表與單篇 API

## v0.7.0 — 記帳模組、認證強化與安全修復（2026-06-01）

**Finance（記帳理財）模組正式上線**，這是這個階段最大的新功能：

- 新增帳戶、分類、交易、預算、目標、儀表板、報表 REST API（`/v1/finance/*`），模組權限集中於 `finance_router`
- ORM 七張表、金額全程 `Numeric(14,2)`；交易支援轉帳、調整加減與回滾、目標進度與綁定帳戶
- 帳戶／交易改軟刪除；預算明細支援批次刪除；bootstrap 建立系統預設分類
- 新增 `POST /auth/google/android`；登出改為公開端點，同時支援 Cookie 與 Bearer
- 安全修復：Finance 交易 PATCH 補上 `category_id`／`goal_id` 擁有權驗證（IDOR）；餘額計算改 Decimal 運算 + `SELECT FOR UPDATE`；`DietLog` serving_count 為 0 時避免除以零錯誤

## v0.8.0 — 部署備份、Bootstrap 冪等修正與核心維運強化（2026-06-14）

- 新增備份容器：每日 UTC 18:00（台灣 02:00）執行 `pg_dump`，壓縮後以 rclone 上傳 Google Drive，本地依保留天數自動清理
- 修正系統財務分類重複插入的 bootstrap 邏輯（先查後插、固定 `client_uuid`）
- PostgreSQL 密碼改用 `SecretStr`；Bootstrap 初始化改批次 insert，降低啟動時的 O(N) 查詢

## v0.8.1 / v0.8.2 — 備份容器修正（2026-06-14）

小版本連發：v0.8.1 修正備份容器 `pg_dump` 版本與正式環境 PostgreSQL 18 不符的問題；v0.8.2 修正 v0.8.1 上線後備份服務環境變數／掛載設定錯誤，兩支都是純部署層級的緊急修正，不影響業務邏輯。

## v0.9.0 — 數值精度、記帳語意、安全修補與架構重構（2026-06-27）

一次規模很大的架構收斂版本：

- **記帳語意**：定義負債帳戶（信用卡、貸款）餘額語意（欠款為正數），交易 delta 計算隨帳戶性質反轉方向
- **數值精度**：資料庫欄位 Float 全面改 Numeric，新增 `app/shared/numeric.py`（`to_decimal`、`decimal_round` 等），營養／健康／健身／記帳業務層全程 Decimal 運算；引入 `ApiDecimal` 讓內部 Decimal 序列化為 JSON number
- **時區入口統一**：`app/utils/date_utils.py` 區分「Instant」（`now_utc()`）與「Calendar」（`today_tpe()` / `now_tpe()`）兩種語意
- **SQLAlchemy 架構**：全專案 relationship 改 `lazy="raise"`，Repository 以 `joinedload` / `selectinload` / `noload` 顯式載入，避免隱性 N+1
- **安全性**：修補 Fork IDOR 漏洞（複製他人私人食物／動作被拒絕）
- **API 重組**：endpoints／docs 依領域子目錄重組，導入 Endpoint 三層註解契約

## v0.10.0 — 安全強化、Note/File 重構、UUID 原生型別與 Code Review 結案（2026-07-02）

第一輪深度 Code Review 工程修復收尾：

- **安全性與認證**：Permission Epoch 取代舊版 reauth flag，JWT 直接嵌入 `perm_epoch`；`refresh_token` 改用 Redis `SET NX` 原子佔用舊 JTI，修復併發換證問題；Google OAuth 拒絕未驗證 Email 與已停用帳號
- **Note / File**：筆記圖片改走 `note_file_attachments` 中介表，不再綁定/清除 `FileResource`；上傳大小上限 10MB 提升到 50MB；Admin 檔案列表改分頁
- **Nutrition / Health / Fitness**：FoodItem／Exercise 補上併發冪等（partial unique index + SAVEPOINT 重查）；`BodyMetric` 量測日建立後不可變
- **資料庫**：`client_uuid`、`user_uuid` 全面改為 PostgreSQL 原生 UUID 型別

## v0.11.0 — 使用者偏好 JSONB 與 Google OAuth 文件對齊（2026-07-07）

- `user_profiles` 新增 `preferences` JSONB 欄位，`PATCH /users/me` 支援 partial merge，前端飲食紀錄搜尋捷徑（`search_keywords`，最多 12 筆）就是靠這個欄位存
- Google OAuth 系列端點的 OpenAPI 錯誤回應改對齊實際會拋出的 `AppExceptionError`

## v0.12.0 — Finance 帳戶階層、目標必綁帳戶與安全／不變式結案（2026-07-08）

- **帳戶階層**：`finance_accounts` 新增自關聯 `parent_id`，父帳 `current_balance` 為自有餘額、`family_balance` 為本戶＋子帳總額；新增帳戶結案（close）API
- **目標模型**：儲蓄目標的 `linked_account_id` 改為必填、僅允許葉子帳戶；移除手動進度 PATCH API，進度一律由帳戶餘額變動同步
- **安全與不變式**：非轉帳交易不得帶 `transfer_account_id`；目標改軟刪除以保留歷史交易連結

## v0.13.0 — Use Case 分層收斂、型別安全整理與 Code Review 全項結案（2026-07-13）

- 把 File、Note、Auth 的跨 feature 業務編排上移至 `use_cases/` 層：新增 `AdminFileUseCase`、`PublicNoteUseCase`，File feature 不再直接 import Note／Food／Exercise model
- 移除 `FileResource` 已廢棄的 `resource_type`／`resource_id` 欄位，綁定狀態全面改由業務實體 `is_bound` 判定
- Token、註冊流程改用 `TypedDict` 取代裸字典傳遞；拆分多個超過 50 行的函式
- Insights TDEE 校正改為早晨量測半開區間，修正短區間分子分母不一致造成的系統性偏差
- `docs/code-review/` 改為單一 `current.md` 活文件，取代輪次歸檔流程

## v0.14.0 — 認證、資料完整性與資源生命週期更新（2026-07-19）

一次涵蓋面很廣的安全與資料完整性版本，包含一個 **BREAKING CHANGE**：

- **認證**：受保護 API 統一改為 **HttpOnly Cookie Session**，移除 Bearer Header fallback、JSON JWT 回傳及 Android Google Sign-In endpoint；新增權限 epoch 預發布與單調遞增 Redis 同步機制，Redis 預發布失敗時 fail-closed
- **Finance 完整性**：涉及封存帳戶的歷史交易改為唯讀；交易建立/修改/刪除統一鎖定完整帳戶關係圖；修正轉帳其中一側缺失時可能產生的單邊餘額回沖
- **公開目錄與 Fork**：新增 Exercise／FoodItem Admin 全域列表查詢 API；公開資源 identity 定義為大小寫不敏感的 `name + brand`／`name + part`；用資料庫 partial unique index 防止並行建立重複公開資源；代表圖片定義為 Admin 管理的共享 live asset
- **Note／File 生命週期**：限制單篇筆記最多引用 100 個唯一本站檔案；孤兒檔案清理加上 24 小時 grace period
- **備份與還原**：uploads 圖片納入資料庫備份的相符 recovery set；要求 production restore 後輪替 `SECRET_KEY` 並撤銷還原前簽發的 Token

## v0.15.0 — 後端安全性、資料一致性與架構修正（2026-07-28）

第二輪 Backend Code Review 全面修復收尾：

- **Auth**：Google OAuth／Redis／Turnstile 等外部依賴的 failure path 統一轉譯為 typed 503；修正 Permission Epoch 的 DB commit／Redis 同步時序，避免權限撤銷後因 TTL 過期回填舊 epoch；收斂「唯一 Admin」不變量，防止一般 User 被提升為 Admin 或唯一 Admin 被停權
- **Finance**：統一 Account／Transaction／Category／Budget／Goal 寫入路徑為「寫入 → refetch → DTO → commit」；修正分頁缺少 id tie-breaker 的跨頁不穩定問題；禁止負債帳戶綁定儲蓄目標
- **Nutrition／Health／Fitness／File**：分頁查詢全面補上 id tie-breaker；修正 Exercise PATCH 因 stale loader 導致 `image_url` 誤顯示為 null 的問題
- **架構**：修復 `shared/numeric.py` 洩漏 nutrition 專屬業務邏輯的架構問題；移除確認無呼叫端的死程式碼
- 測試：`make test` 1178 項全數通過

## v0.15.1 — 強化認證安全性與部署權限控管（2026-07-29）

- 修復 login timing side-channel：統一帳號不存在與密碼錯誤的回應耗時，避免被用來枚舉帳號
- 修復登出時 JTI 黑名單寫入耦合問題，避免 access token 撤銷失敗連帶阻擋 refresh token 撤銷
- `pending_registration_store` 樂觀鎖迴圈加上最大重試次數與退避機制
- 備份容器改以非 root 使用者執行；Dockerfile 與 GitHub Actions 供應鏈釘選（digest／commit SHA）
- 強化 Nginx 安全標頭並停用版本資訊揭露

## v0.16.0 — PWA 離線同步全模組收斂、建立即分支覆寫與系統分類端點（2026-08-05）

呼應前端 v0.25.0 的離線架構升級，這是後端把 **PWA 本地鏡像離線同步**補齊到全部業務模組的版本：

- `BodyMetricLog`／`Exercise`／`WorkoutSession`／`DietLog`／`FoodItem`／Finance（Account、Category、Budget、Goal、Transaction）全部補上 `/sync` 增量端點，依 `updated_at` 游標分頁回傳異動紀錄（含已刪除）
- 上述資源皆補上 `client_uuid` 冪等建立鍵，離線裝置重送同一筆請求可安全重試
- 新增跨模組 `GET /sync-status`，彙總各模組最新 `updated_at` 供前端判斷是否需要拉取
- 新增 `GET /finance/category-defaults`：系統預設分類清單，故意不掛 FINANCE 模組權限，只需登入即可讀取，供尚未開通記帳模組的裝置種子本機分類表
- **建立即分支（Fork-on-Create）**：Exercise／FoodItem 手動建立撞名時一律回傳私人 fork，並用使用者本次送出的內容覆寫 fork（不論是新建立還是既有的 fork）
- 修正 PWA 同步 code review 過程中發現的軟刪除唯一約束問題（`body_metric_logs` 與 Finance 五項資源的 `get_by_user_and_client_uuid` 補上 `deleted_at` 過濾），避免離線重送誤判已封存/已刪除資源為既有資源

## v0.16.1 — 細化 Finance 同步檢查點與調整 Catalog scope 行為（2026-08-06）

- Finance `GET /sync-status` 改為提供各子資源（Account／Category／Budget／Goal／Transaction）獨立的 `latest_updated_at`，避免交易資料頻繁更新時誤觸五張表全部重新同步
- 重新定義 FoodItem／Exercise 的 mine/all 查詢範圍：`mine` 改為「我的私人項目 + 我建立且尚未 Fork 的公開項目」，`all` 改為「所有公開項目 + 我的私人項目」，更符合 Fork-on-Create 的實際使用情境

## v0.16.2 — 修正 Finance 分類刪除誤判軟刪除交易引用（2026-08-06）

修正一個資料一致性小 bug：先前判斷分類是否仍被交易使用時，沒有排除已軟刪除的交易，導致使用者刪完所有引用交易後，分類仍被誤判為「仍有引用」而無法刪除。本次修正讓交易引用檢查與子分類檢查邏輯保持一致。

## v0.17.0 — 新增聊天室、公開筆記留言與管理員批量授權功能（2026-08-15）

自 v0.16.2 以來規模最大的一次功能擴張，新增兩個即時互動功能與一項管理效率工具：

- **即時推播基礎設施**：新增 `app/core/realtime/`，以 Redis Pub/Sub 讓正式環境多個 uvicorn worker 之間互通即時事件——`ConnectionManager` 在單一 worker 記憶體內管理連線並依 room 分組，`RealtimeSubscriber` 於啟動時 `psubscribe` 訂閱頻道並轉發給本 worker 連線，這套基礎設施同時被留言與聊天室兩個功能共用
- **公開筆記留言（新功能）**：`comments` 併入既有 `note` feature（無獨立領域身份），支援頂層留言與一層回覆、匿名顯示、軟刪除保留串位置；筆記作者與 admin 可代刪他人留言；WebSocket（`GET /notes/{note_id}/ws`，免登入）即時推播新增／編輯／刪除
- **聊天室（新功能，`app/features/chat/`）**：房間建立（需 CHAT 模組權限）／查詢／改名／刪除，公開或密碼保護；房主可踢人、解封、代刪訊息、編輯房間設定；訊息 CRUD（編輯限時窗、刪除無時限）；WebSocket 即時收發訊息／成員名單／在線人數，採 accept-before-authorize 搭配自訂 close code（4001 封鎖／4002 密碼錯誤）區分斷線原因；新增 `ChatEventType.JOINED` 事件解決「`accept()` 後 `authorize_and_join()` 尚未 commit 就被前端拉資料」的 race condition；在線人數採 Redis Hash + 滑動 TTL
- **管理員批量授權**：新增 `POST /admin/modules/grant-bulk`，一次為多個或全部使用者開通指定模組，不必等使用者各自申請
- **既有模組修正**：Finance 分類刪除排除已軟刪除交易引用、子帳戶關閉時的透支反向轉帳處理；Fitness Exercise PATCH 授權補上 admin 放行
- **文件與測試**：完成一輪全 codebase 深度審查（BE-01～BE-10）並修復全部發現，CONTEXT.md 補上 Chat 網域語言章節，補齊 REST 授權矩陣與 WS 端點層級測試
- 部署需執行 `alembic upgrade head`（新增 comments、chat_rooms/chat_room_members/chat_messages 表），並需搭配前端同步的 `ModuleCode.CHAT`、Chat WS `joined` 事件契約

## v0.17.1 — 批量授權併發資料遺失修復與即時推播連線洩漏修復（2026-08-15）

v0.17.0 上線後一輪深度程式碼審查的修復版本：

- **批量授權併發資料遺失（High）**：`_resolve_grant_insert_conflict` 原本用整個交易 `rollback()` 處理併發 INSERT 衝突，會靜默抹除同批次其他已 flush 使用者的授權資料；改用 `session.begin_nested()`（SAVEPOINT），比照專案既有慣例
- **API 契約收斂**：`grant-bulk` 的 `user_ids` 改為必填、上限 100 筆，移除「省略代表全部使用者」語意，避免無上限批次造成單一巨大交易
- **即時推播連線洩漏（Medium）**：`RealtimeSubscriber._listen_once` 的 `psubscribe` 移入 try 區塊，修正重連迴圈下 Redis 共用 connection pool 的洩漏
- 批量授權 commit 後的 epoch 修復迴圈個別失敗只記錄警告，不再讓已成功 commit 的操作對外回傳失敗

## v0.18.0 — 聊天室離線訊息 Web Push 推播（2026-08-17）

聊天室原本只有連著 WebSocket 才收得到即時訊息，這版補上「App／分頁沒開著也能收到通知」的能力：

- **Notification（新 feature）**：新增 `push_subscriptions` 表，`endpoint` 全站唯一、換裝置或帳號重新訂閱直接覆寫歸屬；`NotificationService` 用 `pywebpush` 的 `webpush_async` 非阻塞送出，遇到 404／410 自動清除失效訂閱；新增 `POST`/`DELETE /v1/notifications/subscriptions`
- **跨 feature 整合**：新增 `app/use_cases/chat/notify_offline_members_use_case.py`，聊天室訊息送出時過濾在線／被封鎖／發送者本人後對其餘離線成員推播，避免 `ChatMessageService` 直接依賴 `NotificationService`（違反 Service 禁止跨 feature 依賴的規則）；推播失敗只記 warning，不影響訊息本身送出
- **穩定性**：`webpush_async()` 補上 10 秒逾時保護，避免此呼叫鏈與聊天室 WebSocket 共用同一個 `AsyncSession` 時，因無逾時的第三方呼叫卡住整條連線
- 新增 `VapidConfig`，公鑰透過既有 `GET /options` 曝光給前端
- 新增跨專案發版前 review SOP（以 dev 上最近一筆 `chore: back-merge main` commit 為基準點解析待審範圍）

## v0.18.1 — 修正正式環境 307 redirect 協定錯誤與部署告警降噪（2026-08-18）

本版修正正式環境完全打不開的路由問題，附帶部署告警降噪：

- **307 redirect 協定錯誤**：nginx 這個 server block 只服務 Cloudflare 終止 TLS 後轉來的流量、本身沒有 `listen 443`，先前 `X-Forwarded-Proto` 用 `$scheme` 永遠送出 `http`；uvicorn 又沒帶 `--proxy-headers`，導致 FastAPI 自動補結尾斜線的 307 redirect 組出 `http://` 開頭的 Location，瀏覽器從 https 頁面過去會被擋掉——任何漏斜線的請求在正式環境上都會整個失敗（由前端推播設定頁的 `GET /v1/options` 觸發並發現）。修正為 nginx 寫死 `X-Forwarded-Proto: https`，uvicorn 加上 `--proxy-headers --forwarded-allow-ips='*'`
- **部署告警降噪**：`RealtimeSubscriber` 重連新增 `_ALERT_AFTER_CONSECUTIVE_FAILURES=3`，未達門檻只留本機 warning、不送 Sentry，連續失敗到門檻才真正告警，避免部署換版時舊容器網路被拆掉造成的一次性、會自動復原的斷線，每次發版都變成一則無害卻嚇人的 Sentry 新 issue

## v0.19.0 — 人生計算器新 API、限流微調，以及全站深度審查修復（2026-08-26）

新增人生計算器（追蹤對象、人生目標）後端功能，配合前端新增的公開文章標籤快篩調整限流額度，並收斂全站深度審查發現的問題：

- **新功能**：新增人生計算器 API，`LifeCalculatorPerson`／`LifeGoal` 的 CRUD 與資料表
- `public_note_read` 限流額度由 20 次／60 秒調高為 60 次／60 秒，配合前端新增的標籤快篩 UI，避免正常瀏覽誤觸 429
- **修復與強化**：修復全站深度審查 BE-01～BE-08 與 2026-08-21 全站深度審查共 17＋10 項發現；修復 B14 新一輪 diff 審查 7 項發現；realtime pub/sub 訂閱者清單抽離至 `registry.py`，`rate_limit`／`request_ip` 搬離 `core/setup/`
- **文件與測試**：新增本份後端版本演進紀錄文件；補充留言／聊天 WebSocket 全鏈路教學註解

## v0.20.0 — 新增 Admin 測試信件 API，換網域後可快速驗證 Resend 是否正常寄信（2026-09-02）

新增 `POST /v1/admin/email/test-send`（superuser-only），讓 Admin 不用另外註冊帳號、走完整驗證信流程，就能指定任一收件信箱測試目前 Resend 設定是否還能正常寄信；換網域或調整寄件網域後可快速自我檢查：

- `ResendEmailSender` 新增 `send_test_email()`：與既有驗證信寄送不同，Resend 未設定時直接拋錯，不靜默略過
- 新增 `TestEmailRequest`／`TestEmailResult` schema，新增獨立限流設定（預設 5 次／60 秒）避免誤觸消耗額度
- 補齊 `send_test_email` 三種情境單元測試（未設定、成功、Resend 拋例外）；新增 API 整合測試，涵蓋非 admin 拒絕、成功寄送、Provider 未設定錯誤傳遞、Email 格式驗證、限流觸發五種情境
- 合併發版前 code review：修正未使用限流依賴參數命名，對齊全站既有慣例

## v0.20.1 — 收尾 2026-09-07 深度審查發現，人生計算器／測試信件 API 修正（2026-09-10）

修復性發版，收尾 2026-09-07 全端三段式深度審查（前端／後端／跨端）留下的發現，涵蓋人生計算器與 Admin 測試信件 API 的驗證與行為修正：

- 修復 2026-09-07 深度審查 L-10～L-14、M-09／M-10／L-15／L-16，並將剩餘項目記入 `known-design-decisions`
- 歸檔 2026-09-07 全端三段式深度審查結果至 code review 文件

## v0.21.0 — 開放使用者上傳動作／食物代表圖片 API（2026-09-11）

- 新增動作／食物代表圖片上傳 API：目標為公開根項目時直接替換（Wiki 協作模式，比照 PATCH 修改文字欄位）；目標為使用者自己的 Fork 時只影響自己的複本
- 修復 code review 發現的孤兒檔案風險與權限缺口
- 訓練紀錄查詢改為預先 join 動作代表圖片，避免前端另外查詢
- 補齊對應的 API 整合測試

## v0.22.0 — 使用者偏好新增筆記標籤快篩（note.tag_shortcuts）（2026-09-11）

配合前端個人筆記頁新增的標籤快篩按鈕，補上對應的使用者偏好欄位：

- `UserPreferences`／`UserPreferencesPatch` 新增 `note.tag_shortcuts`（比照既有 `diet_log` 搜尋捷徑機制，最多 12 個、單一標籤 50 字），`PATCH /v1/users/me` 可整包替換
- `preferences` 本身是既有 JSON 欄位，此次不需要資料庫 migration

## v0.22.1 — 修復一般使用者圖片上傳超過 nginx body size 限制（2026-09-12）

修復性發版：一般使用者透過手機上傳動作／食物代表圖片時，照片幾乎都超過 nginx 全域 1MB 上限，導致請求送到一半被中斷。

- nginx 補上與 admin 端相同的 `client_max_body_size 50M` 規則，涵蓋 `PATCH /v1/exercises/{id}/image` 與 `/v1/food-items/{id}/image`
- 補上 v0.19.0～v0.22.0 後端開發紀錄（即本文件）

## v0.23.0 — 新增約會邀請功能、素材庫上傳與筆記審核制後端（2026-09-19）

這個版本規模較大，同時涵蓋一個全新功能骨架與既有筆記公開機制的治理收斂：

- **約會邀請（新 feature，`app/features/date_invite/`）**：新增 `DateInvite`／`DateInviteLocation`／`DateInviteGuest`／`DateInviteResponse` 等 Model、Repository、Service、API，含 cute 風格欄位供免登入訪客查看與回覆邀請
- 修正 date_invite 關聯在 `lazy="raise"` 架構下的序列化錯誤，補齊對應 OpenAPI 文檔
- **公開筆記治理**：筆記公開機制改為 Admin 審核制，非 Admin 使用者送出公開請求後僅進入待審狀態，不再直接公開
- **素材庫（Admin）**：新增 Admin 素材庫上傳，支援影片與 `purpose` 分類，孤兒檔案清理排除素材庫用途
- 修復發版前審查發現的 date_invite 地點對素材庫檔案孤兒判斷缺口（BE-M01）
- 本輪已完成發版前跨端 code review（前端／後端皆無阻塞待辦）

## v0.24.0 — 新增 Admin 直接下架已公開筆記功能（2026-09-19）

延續 v0.23.0 的筆記審核制，補上事後治理手段：

- 新增 `GET /admin/notes/public`：Admin 瀏覽全站公開筆記（含作者 `user_id`），供尋找需下架的內容
- 新增 `PATCH /admin/notes/{note_id}/takedown`：將已公開筆記直接改為不公開，屬於審核流程之外的即時下架，語意上不同於「拒絕審核」
- 下架後作者重新申請公開會重新進入 pending 審核佇列，不會跳過審核（已有整合測試驗證）
- 本輪已完成發版前跨端 code review（前端／後端皆無阻塞待辦）

## v0.25.0 — 新增候選地點新增／移除 API 與訪客文字回覆功能（2026-09-21）

約會邀請功能上線後第一個迭代版本，補齊發起人管理候選地點與訪客留言的能力：

- 新增 `PATCH`／`POST`／`DELETE /v1/date-invites/{invite_id}/locations`：候選地點批次改文案／順序、新增、移除
- 訪客提交回覆新增 `message` 文字欄位（`GuestResponseSubmit`／`GuestViewRead`／`GuestResponseRead`）
- 修復：訪客撤回赴約時一併清空舊選擇的候選地點與時段，避免永久擋下候選地點移除（發版前 review 發現）
- 補齊 date-invite feature 的 Service／Use Case／Schema 單元測試
- 本輪已完成發版前跨端 code review（前端／後端皆無阻塞待辦）


## v0.25.1 — 修復約會邀請軟刪除後訪客連結未失效，補齊生命週期測試（2026-09-22）

發版前審查（M-EVAL-01）發現的約會邀請缺口：

- 修復：host 軟刪除邀請後，原訪客 token 仍可讀取內容並在原狀態允許時回覆，未依 OpenAPI 契約全數失效；訪客端唯一 token 查詢入口改為過濾父任務 `deleted_at`，刪除與訪客寫入（response／rsvp）共用父任務列鎖，避免兩者交錯造成不一致狀態
- 新增 date_invite 完整生命週期 API integration 測試（真實 PostgreSQL）：回覆、日期邊界、定案自動確認、定案後拒絕 response／RSVP、確認撤回，以及兩個方向的真實鎖等待併發案例
- 文件維護：README／CONTEXT.md 補齊 chat／notification／life_calculator／date_invite 說明，更正過時記載，並把已結案的審查報告整理到 archive

## v0.26.0 — 新增背景 worker 部署框架，修正聊天室與約會邀請邊界問題（2026-09-24）

第一次把「API 之外的背景處理」變成正式的部署元件：

- 新增 `image_toon` worker 骨架：`workers/` 下獨立 Dockerfile 與 `image-toon` dependency group，透過 Redis Streams consumer group 逐筆處理 Job；當時轉換邏輯是空殼，只驗證流程
- 部署：CI 多 build／push `fatkai-api-image-toon` 映像；worker 屬於 `workers` profile（預設不啟動），build 或部署失敗只記錄警告，不影響 API 部署
- 修復（chat）：WebSocket 加入失敗時未清理 hub 登記與在線計數；聊天室詳情的在線使用者 ID 僅對有效成員、房主與 Admin 可見
- 修復（date-invite）：台北曆日邊界、無效時間區間與無時區時間輸入的驗證
- 修復（finance）：Budget 改為分類驗證通過後才寫入
- 文件：OpenAPI 說明對齊實際行為；新增全端專案評價與分頁游標契約回歸測試

## v0.27.0 — 圖片轉換接上 SD 模型，風格改由後台管理並開放使用者調整參數（2026-09-26）

背景 Worker 從空殼變成真正能轉圖：

- worker 接上 Stable Diffusion 1.5（CPU）：依 Job 帶來的生成參數轉換，快取主模型與 LoRA 設定，結果輸出 WebP；模型檔缺漏、執行或寫檔失敗都回報 failed，不讓 worker 崩潰
- 風格改存資料庫（ADR-0009）：新增 `/admin/image-transform` 風格新增／修改／刪除、模型清單與試跑；migration 內建 `cartoon` 與 `illustration`
- 使用者 API：新增 `GET /image-transforms/options`；建立 Job 改傳 `style_id`（破壞性變更，需搭配前端 v0.37.0），可調整 strength、steps、guidance_scale、seed，Job 保存完整參數快照
- worker 每 60 秒掃描 models 目錄並回報模型清單與 LoRA 建議觸發詞
- 逾時改為分段：排隊超過 24 小時、開始處理後超過 1 小時才標記失敗，避免長時間 Job 造成連鎖逾時
- 部署：worker 唯讀掛載伺服器 models 目錄、新增 Hugging Face 快取 volume、記憶體上限 9g 並禁用 swap、CPU 讓 API 優先
- 修復（auth）：commit 後修復 permission epoch 時移除預發布的 TTL

## v0.28.0 — 深度程式碼審查修復、Redis 權限隔離與部署強化（2026-10-01）

彙整 v0.27.0 之後一整輪全專案深度審查的修復，已確認缺陷全數處理，其餘取捨一律寫進 known-design。含破壞性 API 契約變更，須與前端 v0.38.0 同時上線：

- 新功能：所有 sync endpoint 支援 keyset 游標，翻頁途中資料被更新也不會永久漏同步；模組停用改為即時維護開關（一般使用者回 503 `MODULE_UNAVAILABLE`），移除 Module DELETE；Admin 待審筆記全文 API
- 破壞性契約：Guest token 改走 `X-Guest-Token` header；推播取消訂閱改為 DELETE JSON body；Chat 成員清單改為分頁物件；insights 的 `formula_tdee_per_day` 改為不含 offset 的公式 TDEE
- 資料庫 migration：約會邀請定案地點快照、`uq_food_fork` 排除已刪除列、`users.email` 一律轉小寫（忽略大小寫後有重複會中止並列出）
- 安全與部署：Redis 改以 aclfile 啟動，Worker 使用專用使用者，只能碰自己的 Stream 與模型清單 key；發版 workflow 首步驗證 ref 必須是 `refs/tags/vX.Y.Z`；Postgres 資料 volume 改掛官方路徑 `/var/lib/postgresql`
- 修復與測試：結果重送誤刪輸出檔、Insights 日期極值等多項缺陷，並補 Result Consumer、代理鏈 IP、schema server default 回歸測試（2164 項通過）
- 審查機制：全面審查在此收尾，之後改為每次發版前只審查「自上次發版以來」的變更並核對前後端契約

## v0.29.0 — 新增公開導覽文章端點（2026-10-02）

讓前端首頁導覽與「所有功能」卡片可以優先顯示站方撰寫的導覽文章。無 migration、無破壞性契約變更，但須先於前端 v0.39.0 上線：

- 新增免登入的 `GET /v1/notes/public/guides?type=...`，沿用公開筆記讀取限流
- `type` 只接受系統模組代碼（`ModuleCode`，模組說明）或情境主題（`GuideTopic`），不接受任意標籤
- 只回傳 admin 角色且啟用中作者發佈、`visibility=public`、未刪除且帶有 `guide:<type>` 標籤的筆記，一般使用者加同樣標籤不會被撈到；依建立時間由舊到新、最多 20 篇
- 由 `PublicNoteUseCase` 協調查詢 admin 使用者 id，note 不直接依賴 User
- 文件：新增後端發版 SOP（推 tag 觸發 CI 部署，成功後自動回灌 dev）

## v0.29.1 — 圖片轉換原圖上限放寬至 50 MB（2026-10-02）

- 修正手機照片超過 nginx 全域 1M 上限，上傳途中被中斷、前端請求卡死：圖片轉換相關端點新增獨立 location（`client_max_body_size 51M`）
- 圖片轉換原圖上限由 10 MB 放寬至 50 MB；一般圖片上傳仍維持 10 MB。worker 本來就會把原圖縮到長邊 256～1024 px 才轉換，不增加處理成本

## v0.30.0 — 新增圖片轉換紀錄刪除 API（2026-10-02）

- 新增 `DELETE /v1/image-transforms/{job_id}`：pending 回 409、他人或不存在回 404；單一 commit 刪除 Job 與未被引用的檔案，commit 後才刪除磁碟檔
- 引用檢查涵蓋其他 Job、Note 附件、FoodItem、Exercise、DateLocation

## v0.31.0 — 目錄搜尋範圍與相關度排序，強化上傳限流與就緒檢查（2026-10-04）

全部為向下相容的新增，前端須在本版上線後再發版：

- 食物庫／動作庫 scope 新增 `public`（僅公開）與 `unused_public`（未 Fork 且自己的紀錄未引用過）；新增 `mine_first` 參數
- 有關鍵字且預設排序時依相關度排序：名稱完全符合 > 開頭符合 > 包含 > 僅其他欄位符合；共用邏輯抽到 `app/shared/catalog_search.py`
- 新增 `make openapi-export` 離線匯出 OpenAPI，與 `/ready` 就緒檢查（查 PostgreSQL 與 Redis，nginx 對外回 404）
- 安全與效能：一般使用者圖片上傳限流（每分鐘 20 次）、bcrypt 改在執行緒池並限制並行數、DB 連線池由 20 縮為 10
- 修復：其餘搜尋端點補上 LIKE 萬用字元跳脫

## v0.32.0 — 健身指導（教練與學員）與體重趨勢分析（2026-10-06）

前端須同步發版 v0.42.0（後端先上線）：

- 健身指導 `/v1/coaching`：教練私人邀請（單次使用、7 天期限、只存 token 雜湊）、指導關係（任一方可解除、立即失效）、教練模板庫、每週課表與指定日期特別安排；動作只能引用 Public Exercise，課表為快照（ADR-0011）
- 教練可讀取學員 Workout Log，學員 id 只取自有效關係；學員可把課表帶入訓練編輯器
- 新增 `FITNESS_COACHING` 模組，需由管理員核准給教練
- `GET /v1/body-metrics/trend`：EWMA 趨勢、7 日平均、回歸速度分類、停滯與水分波動標記、週統計與目標預估，並輸出黃金資料供前端本機運算比對
- migration：新增 coaching 與 training 相關資料表
- 修復：趨勢目標體重與查詢日期加上範圍限制，避免 500；計畫 PUT 取代時版本號延續；特別安排並行搶同一天一律回 409

## v0.33.0 — 食物廠商、分類、過敏原與管理員商品匯入（2026-10-09）

最新版本。食物庫把「商品品牌」與「販售通路」分開，須先於前端上線，API 契約為向下相容的新增（ADR-0012）：

- 食物新增廠商（多對多）、分類、製造商、咖啡因、過敏原（null 未知／`[]` 來源標示無）與外部圖片網址；搜尋新增 `vendor_id`、`channel`、`category_id` 篩選，智慧搜尋只優先顯示自己的私人 Fork
- 新增廠商與分類 API（Admin 維護、一般使用者唯讀），`/v1/options` 提供通路與過敏原標籤
- 新增 `POST /v1/admin/food-items/import`：先試跑再寫入、整批成功或整批不寫入、單次最多 500 筆；另提供食物與動作代表圖片批量同步到 Fork
- 新增全家商品整理與匯入工具 `scripts/family_mart` 及已整理的匯入檔
- migration：新增廠商、分類相關資料表與食物新欄位，舊 `brand` 為通路的食物改為廠商關聯
- 修復：Fork 複製商品代碼導致匯入食物無法使用；食物軟刪除時釋放廠商商品代碼

---

## 小結

從 v0.1.0 的初版部署，到 v0.33.0 支援 Cookie-only Session、Decimal 全鏈路精度、PWA 全模組離線同步、Redis Pub/Sub 跨 worker 即時推播、免登入訪客互動、背景 Worker 圖片轉換的個人健康、記帳理財、人生目標追蹤、約會邀請、健身指導與食物廠商目錄後端，中間經過了幾次比較關鍵的架構轉折：

1. **v0.3.0**：雙模認證雛形（Header + Cookie）與時區處理標準化
2. **v0.7.0**：Finance 記帳理財模組上線，業務複雜度大幅提升
3. **v0.9.0**：全面 Decimal 精度管線與 SQLAlchemy `lazy="raise"` 顯式載入架構定型
4. **v0.14.0**：認證機制收斂為純 Cookie Session（移除 Bearer Header），是這個階段最大的一次 Breaking Change
5. **v0.16.0**：PWA 離線同步從單一模組推廣到全部業務模組，呼應前端的離線優先架構升級
6. **v0.17.0**：新增 `app/core/realtime/` Redis Pub/Sub 即時推播基礎設施，第一次讓 API 之外的 WebSocket 長連線成為正式支援的架構元件，聊天室與筆記留言兩個即時功能皆建立於此之上
7. **v0.19.0 之後**：新功能開發步調放緩為小顆粒度迭代（人生計算器、Admin 測試信件、圖片上傳、偏好欄位），改以固定節奏的全站／全端深度審查（2026-08-21、B14、2026-09-07 三段式）作為主要品質把關機制，取代早期集中一次結案的大型 Code Review
8. **v0.23.0**：新增約會邀請（date_invite）功能，是第一個核心設計就包含「免登入訪客互動」的業務模組，同時筆記公開機制收斂為 Admin 審核制，往後品質把關進一步固化為每次發版前的常態跨端 code review
9. **v0.26.0 – v0.27.0**：第一次引入 API 之外的背景 Worker（Redis Streams），並讓圖片轉換接上本機 Stable Diffusion，風格改由後台管理（ADR-0008、ADR-0009）
10. **v0.28.0**：全專案深度審查收尾，缺陷全數處理、取捨寫入 known-design，並補上 Redis 權限隔離；之後審查改為「發版前只看上次發版以來的變更」
11. **v0.32.0 – v0.33.0**：新增教練與學員的健身指導關係（ADR-0011），並把食物庫的品牌與通路拆開、加入廠商／分類／過敏原與管理員批量匯入（ADR-0012），資料來源從使用者手動輸入擴展到可批次匯入的商品目錄

這份紀錄會跟前端的版本演進整併，變成一篇完整記錄這個個人專案從 0 到 1 的全端開發文章。
