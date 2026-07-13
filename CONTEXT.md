# Fatkai

一個個人健康追蹤後端服務，讓使用者記錄飲食、體態、健身訓練與筆記。功能以模組為單位，需申請審核才能使用，避免共享資料（如食物資料庫）遭到濫用。

## Language

### 身份與存取

> **`auth` vs `user` feature 邊界**：`auth` 負責身份建立與驗證流程（登入、登出、Token、註冊、OAuth、Email 驗證），`user` 負責已存在 User 的自我管理與管理員操作。`auth` 是唯一合法直接引用 `user` models 和 repositories 的 feature；其他 feature 只持有 `user_id: int` 作為 FK，不直接 import user 模型。



**User（使用者）**：
使用 Fatkai 的人，同時也是被系統管理的帳號主體。每個 User 擁有一個 Role 和一組已啟用的 Module。
_Avoid_: Member（成員）、Account（帳號）

**Role（角色）**：
粗粒度的系統身份，只有 `admin`（管理員）和 `user`（一般使用者）兩種。`admin` 繞過所有 Module 檢查，直接擁有全部功能存取權。
_Avoid_: Permission group（權限群組）

**Module（模組）**：
需要管理員審核才能啟用的功能區塊（例如 nutrition、fitness、health、note）。一般使用者需申請後由管理員批准，才能使用該 Module 的功能。`admin` 不受 Module 限制。Module 清單存在 JWT 的 `active_modules` claim 中，每次請求都即時驗證。
_Avoid_: Feature（功能）、Subscription（訂閱）、Plan（方案）

**Permission Reauth（換證通知）**：
當管理員變更某 User 的 Module、Role 或帳號狀態後，`permission_epoch` 遞增。該 User 持有舊 `perm_epoch` 的 access token 下一個請求即被拒絕，必須 refresh 或重新登入取得新 token。refresh 不會讓舊 access token 恢復有效。

**Token 撤銷（與 Permission Reauth 分工）**：
- **JTI 黑名單**（`token_blacklist:{jti}`）：logout 或 refresh 輪轉後作廢「單一張」token；`permission_epoch` 不變。
- **permission epoch**（`permission_epoch:{user_id}`）：權限版本變更後作廢「該使用者所有舊 perm_epoch」token。

---

### 飲食（Nutrition）

**FoodItem（食物）**：
食物資料庫中的一筆食物資料，分為 Public FoodItem 和 Private FoodItem 兩種。
_Avoid_: Food（食物）、FoodRecord（食物紀錄）

**Public FoodItem（公開食物）**：
社群共同維護的食物資料，所有持有 nutrition Module 的使用者皆可新增或修改，以確保資料長期正確。
_Avoid_: Shared food（共用食物）、Global food（全域食物）

**Private FoodItem / Fork（私人食物 / 分支）**：
從 Public FoodItem 自動衍生的個人副本。當 User 建立 DietLog 時，若參照的是 Public FoodItem，系統自動 fork 一份私人副本供該 DietLog 關聯。之後公開食物的修改不會影響此 Fork。
_Avoid_: Copy（複製）、Clone（複製）

**DietLog（飲食紀錄）**：
使用者某一餐或某一時段的飲食記錄，永遠關聯至一筆 Private FoodItem（Fork），並帶有 Snapshot 欄位。
_Avoid_: MealLog（餐點紀錄）、FoodRecord（食物紀錄）

**Snapshot（快照）**：
DietLog 建立時，從所關聯 Fork 複製的食物名稱、品牌、單位等欄位。即使 Fork 日後被刪除，快照仍保留完整的歷史計算資料，並可加速批次熱量統計，免去 JOIN。
_Avoid_: Denormalized fields（非正規化欄位）

**SearchScope（查詢範圍）**：
查詢 FoodItem 時的模式：`ALL`（全部公開食物）、`MINE`（僅限我的私人食物）、`SMART`（優先顯示我的 Fork，再補公開食物；已有 Fork 的公開食物不重複顯示）。

---

### 體態與運動

**Body Metric（身體數據）**：
靜態健康量測值，例如體重、BMI、TDEE、體脂率。歸屬於 `health` Module。
_Avoid_: Health record（健康記錄）、Measurement（量測值）

**Workout Log（訓練日誌）**：
使用者某次運動訓練的動態記錄。歸屬於 `fitness` Module。
_Avoid_: Exercise log（運動紀錄）、Training record（訓練紀錄）

---

### 筆記（Note）

**Note（筆記）**：
使用者撰寫的個人文章或紀錄，可內嵌圖片，具有三種可見性：`private`（僅自己）、`profile`（在個人公開主頁上可見，待實作）、`public`（任何人皆可訪問）。
_Avoid_: Post（文章）、Article（文章）、Journal（日誌）

---

### 財務（Finance）

**Account（帳戶）**：
使用者的真實資金帳戶，例如現金、銀行帳戶、信用卡、電子錢包、貸款、投資帳戶。每位使用者可擁有多個 Account。帳戶依性質分為 Asset（資產）或 Liability（負債）。

- **資產帳戶**（cash / bank / ewallet / savings / investment）：`current_balance` = 擁有多少錢；收入與轉入增加、支出與轉出減少。
- **負債帳戶**（credit_card / loan）：`current_balance` = **欠款金額（正數）**；建立時 `initial_balance` = 期初欠款；刷卡消費（expense）增加欠款；自銀行轉帳繳卡（transfer 至信用卡）減少欠款。
- **信用額度**（`credit_card_settings.credit_limit`）：僅供 UI 參考；可用額度 = `credit_limit − current_balance`（後端不強制驗證）。
- **封存**：單一入口 `POST /accounts/{id}/close`（`DELETE` 同流程）。有未封存子帳才拒絕；子帳餘額自動轉回母帳。頂層／平鋪資產：可選 `transfer_to_account_id` 將餘額轉出後封存，或不轉直接封存。頂層／平鋪負債：`transfer_to_account_id` **僅能**指向其他負債帳戶（合併欠款；transfer 方向為目標負債 → 待封存負債），**不可**指向資產；繳清欠款須先建立 transfer（付款帳戶 → 此帳戶）。設 `deleted_at` 後自列表隱藏，歷史 Transaction 保留；可建立同名新帳戶（新 id）。
- **父子帳戶（v1）**：`parent_id` 指向父帳戶；僅**一層**子帳。父帳為**容器**（總覽）；`current_balance` = 父帳**自有餘額**（未分配池，由獨立交易維護）；`family_balance` = 自有餘額 + 直接子帳加總。父帳與子帳**皆可記帳／轉帳**。**目標綁定僅能選葉子帳戶**（無子帳的平鋪帳或子帳本身；有子帳的父帳容器不可綁）。
- **葉子帳戶（Leaf Account）**：沒有子帳的帳戶列（`is_leaf=true`）。淨資產以頂層帳 `family_balance` 加總，子帳列跳過，避免父＋子 double count。

_Avoid_: Wallet（錢包）、Fund（資金）

**Transaction（交易）**：
一筆資金異動記錄，類型為 Income（收入）、Expense（支出）、Transfer（轉帳）或 Adjustment（餘額調整）。Transaction 關聯至一個 Account，並可帶有 Category 標籤。Transfer 以**單筆 Transaction** 記錄，`account_id` 為來源帳戶、`transfer_account_id` 為目的帳戶；計算帳戶餘額時需同時計入「此帳戶為目的帳戶」的 Transfer 金額。
_Avoid_: Record（記錄）、Entry（分錄）

**Category（分類）**：
使用者自訂的收支分類，支援層級結構（父分類 / 子分類）。Budget 以 Category 為單位設定，計算時子分類的 Transaction 自動匯總至父分類。
_Avoid_: Tag（標籤）、Type（類型）

**Budget（預算）**：
針對特定 Category 設定的週期性支出上限，週期為 Monthly（每月）或 Yearly（每年），可設定起算日。系統依 Transaction 累加金額與預算對比，提供超支警示。
_Avoid_: Limit（限制）、Quota（配額）

**Goal（財務目標）**：
使用者設定的儲蓄或達成目標，具有目標金額與期限，狀態為 Active（進行中）、Completed（已完成）或 Archived（已封存）。目標**必須**綁定一個**葉子帳戶**（`linked_account_id` 必填）；進度直接採用綁定帳戶的 `current_balance`，`current_amount` 為快取值。典型用法：平鋪帳直接綁定，或先分割子帳再綁定專屬儲蓄桶。達標後可三種路徑：繼續累積（維持 completed）、調高目標金額（餘額不足時可回 active）、或手動結束封存（archived）。
_實作備註_：Transaction `goal_id` 與 `PATCH /finance/goals/{id}/progress` 已廢止（2026-07-08）；詳見 `docs/decisions/known-design-decisions.md` §19。

---

## 已標記模糊

~~**GoalType vs Goal（⚠️ 命名衝突，待解決）**~~ **✅ 已解決（2026-05-28）**：  
`shared/constants.py` 的 `GoalType` 已改名為 `BodyGoalType`（`cut / maintain / bulk`），代表體態/飲食目標；Finance feature 的儲蓄目標保持 `FinanceGoal`。改名已同步至所有 model、schema、use_case 及測試，前端型別需同步調整。

---

## 架構邊界備忘

- `app/shared/` 只放純工具（BaseRepository、AutoSchema、常數、security、型別）——**沒有業務邏輯**。若某段邏輯「很多地方都用到」，先問「這是 use_case 還是該複製」，不要自動放進 shared/。
- Feature 內的純計算 helper 可放在 `feature/utils.py`（單一檔案）或 `feature/utils/` 子模組（多語意拆檔）；同 feature 內擇一組織即可。**硬約束**：不得被其他 feature 引用。跨 feature 協調走 `use_cases/`（use case 讀取某 feature 的 helper 合法）；真跨域共用再評估 `app/shared/`（先問「該複製還是 use case」，不要自動丟 shared）。
- `app/features/<name>/use_cases/` = 單一 feature 內部的複雜多步驟邏輯
- `app/use_cases/` = 需要跨多個 feature 的協調邏輯
- `auth` 是唯一合法直接引用 `user` feature models/repos 的 feature；其他 feature 只用 `user_id: int` FK。
- `file` 是唯一的 Infrastructure Feature，任何 service 可注入 `FileService`。

---

## 範例對話

> **開發者**：「我要讓使用者能查公開食物。」  
> **領域專家**：「他有 nutrition Module 嗎？沒有的話查詢會被 Module guard 擋下。」
>
> **開發者**：「用戶建飲食紀錄時，food_item_id 要指向哪一筆？」  
> **領域專家**：「永遠指向 Private FoodItem（Fork）。如果使用者還沒有這筆公開食物的 Fork，先自動建一個。」
>
> **開發者**：「Admin 需要申請 Module 才能用 nutrition 嗎？」  
> **領域專家**：「不用，Role 是 admin 的話直接跳過所有 Module 檢查。」
>
> **開發者**：「我撤銷了某個 User 的 fitness Module，他馬上就不能用了嗎？」  
> **領域專家**：「是的，下一個請求就會因 permission epoch 過期被拒絕，他必須 refresh 或重新登入；即使 refresh 成功，舊 access token 仍無法使用。」
