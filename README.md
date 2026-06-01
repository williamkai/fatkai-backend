# Fatkai API

> v0.6.0 · FastAPI + SQLAlchemy 2.0 Async + Feature-Oriented Architecture

**Fatkai** 是一個個人健康與財務管理後端服務，涵蓋飲食紀錄、體態追蹤、健身訓練、個人筆記、財務管理等模組，設計為同時支援 **Web（Cookie）** 與 **Android（JWT Bearer）** 客戶端。

---

## 🛠️ 技術棧

| 類別 | 技術 |
|---|---|
| Language | Python 3.14+ |
| Web Framework | FastAPI |
| ORM / DB | SQLAlchemy 2.0 (Async) + PostgreSQL (asyncpg) |
| Cache | Redis |
| Migrations | Alembic |
| Validation | Pydantic V2 |
| Package Manager | uv |
| Linter | Ruff |
| Auth | JWT (HS256) + Google OAuth2 (PKCE) + Google Sign-In (Android) |
| Email | Resend |
| CAPTCHA | Cloudflare Turnstile |
| Error Monitoring | Sentry |
| File Storage | 本地磁碟（`UPLOAD_DIR`，可替換） |

---

## 🏗️ 架構設計

### 目錄結構

```
app/
├── api/
│   ├── v1/
│   │   ├── endpoints/     # Router — 解析輸入、呼叫 service/use_case、包裝回應
│   │   └── docs/          # API 文件字串（summary、responses），不放在 endpoint inline
│   └── dependencies/      # DI 注入，分 core / repos / services / use_cases / auth / permissions
├── features/
│   ├── auth/              # 登入、登出、Token 管理、Email 驗證、Google OAuth
│   ├── user/              # 使用者、個人資料、角色、模組授權
│   ├── nutrition/         # 食物資料庫（FoodItem）、飲食日誌（DietLog）
│   ├── health/            # 體態紀錄（BodyMetricLog）、TDEE 計算
│   ├── fitness/           # 運動項目庫（Exercise）、訓練日誌（WorkoutSession / WorkoutSet）
│   ├── note/              # 個人筆記（Note，支援公開/私人/個人主頁三種可見度）
│   ├── finance/           # 財務管理（帳戶、分類、預算、目標、交易）
│   └── file/              # 圖片/檔案上傳（Infrastructure Feature，可被任何 feature 引用）
├── use_cases/             # 跨 feature 協調邏輯
│   ├── dashboard/         # 每日飲食儀表板（跨 nutrition + health + user）
│   ├── health/            # 體態記錄後計算 BMR/TDEE/目標熱量
│   ├── insights/          # 熱量平衡與體重推估分析
│   └── options/           # 彙總靜態選項（finance enums 等）
├── shared/                # 純工具：BaseRepository、AutoSchema、constants、security、types
├── core/                  # Config、Exceptions、Bootstrap（Admin 初始化）
├── database/              # DB Session、Base ORM、Redis 連線
└── models/                # __init__.py 匯總所有 ORM models（供 Alembic 偵測）
```

### 四層請求流程（嚴格禁止跨層跳躍）

```
HTTP Request
  └─▶ Endpoint（解析輸入、DI 注入）
        ├─▶ Service（單一 feature 業務邏輯 · 擁有 commit 邊界）
        │     └─▶ Repository（SQL 查詢 · flush only，不 commit）
        │               └─▶ ORM Model
        └─▶ UseCase（跨 feature 協調 · 注入多個 Repo / Service）
  ◀─── ResponseSchema[T]（統一 JSON 回應格式）
```

### Feature 跨域規則

| 層級 | 跨 feature 引用 |
|---|---|
| `models/` | ✅ FK 引用合法 |
| `repositories/` | ⚠️ 盡量避免 |
| `services/` 之間 | ❌ 禁止水平依賴 |
| 任何 service → `file/` | ✅ `file` 是 Infrastructure Feature |
| 需跨 feature 協調 | ✅ 用 `use_cases/` |

---

## 🗄️ 資料庫設計

### 使用者與授權（`auth` / `user`）

| 資料表 | 說明 |
|---|---|
| `users` | 主帳號，支援本地帳密與第三方登入（password_hash 可為 null） |
| `user_profiles` | 1:1 個人資料（暱稱、性別、生日、頭像、巨量營養素比例、目標設定） |
| `user_roles` | 角色定義（admin / user），含 JSON 權限清單 |
| `user_module_access` | 使用者對各功能模組的授權狀態（pending / active / rejected / revoked） |
| `user_social_accounts` | 第三方登入綁定（provider + provider_id，支援 Google） |
| `system_modules` | 系統功能模組清單（可動態新增/停用） |

**模組代碼（`ModuleCode`）：**

| 代碼 | 功能 | 預設啟用 |
|---|---|---|
| `EXERCISE_LIB` | 運動項目庫 | ✅ |
| `FOOD_LIB` | 食物資料庫 | ✅ |
| `BODY_METRIC` | 體態紀錄 | ✅ |
| `DIET_LOG` | 飲食日誌 | ✅ |
| `WORKOUT_LOG` | 訓練日誌 | ✅ |
| `FILES` | 檔案上傳 | — |
| `NOTE` | 個人筆記 | — |
| `FINANCE` | 財務管理 | — |

---

### 營養模組（`nutrition`）

| 資料表 | 說明 |
|---|---|
| `food_items` | 食物資料庫，支援公開/私人、Fork（`parent_id` 自參照）、多圖片 |
| `diet_logs` | 飲食日誌，記錄時同時快照食物名稱與營養數值（解耦食物異動） |

**`food_items` 重要欄位：**
- `parent_id` → Fork 來源（公開食物被 Fork 後，私人版本不影響原始資料）
- `is_public` → 公開資料庫或私人食物
- `snapshot_*` 欄位（在 `diet_logs`）→ 記錄當下快照，事後修改食物不影響歷史紀錄

---

### 健康模組（`health`）

| 資料表 | 說明 |
|---|---|
| `body_metric_logs` | 每日體態紀錄，含 BMR / TDEE 計算結果快照、目標熱量、熱量缺口設定 |

- 記錄時自動計算 BMR（Harris-Benedict）、TDEE（`activity_level` 乘數）、`target_calories`
- `goal_type`：`cut`（減脂）/ `maintain`（維持）/ `bulk`（增肌）

---

### 健身模組（`fitness`）

| 資料表 | 說明 |
|---|---|
| `exercises` | 運動項目庫，支援公開/私人、Fork（`parent_id`）、部位分類、多圖片 |
| `workout_sessions` | 訓練日誌主表（標題、備註、開始/結束時間） |
| `workout_sets` | 訓練組次，含動作、組序、重量、次數、RPE、休息秒數 |

---

### 筆記模組（`note`）

| 資料表 | 說明 |
|---|---|
| `notes` | 個人筆記，支援 JSONB tags、三種可見度（`private` / `profile` / `public`） |

---

### 財務模組（`finance`）

| 資料表 | 說明 |
|---|---|
| `finance_accounts` | 帳戶（現金、銀行、信用卡、投資等），含幣別、初始/現餘額 |
| `finance_credit_card_settings` | 1:1 信用卡設定（信用額度、帳單日、繳費日、預設還款帳戶） |
| `finance_categories` | 分類（收入/支出/轉帳），支援系統預設與使用者自訂、父子巢狀結構 |
| `finance_transactions` | 交易記錄（收入/支出/轉帳），關聯帳戶、分類、目標 |
| `finance_budgets` | 預算（週期：月/週/自訂帳單日），含總上限 |
| `finance_budget_items` | 預算項目（預算 × 分類 × 金額上限） |
| `finance_goals` | 儲蓄目標（目標金額、截止日、狀態、關聯帳戶） |

**交易類型（`FinanceTransactionType`）：** 收入 / 支出 / 轉帳 / 儲蓄存入

---

### 檔案模組（`file`）

| 資料表 | 說明 |
|---|---|
| `file_resources` | 上傳檔案記錄，`resource_type` + `resource_id` 關聯到對應資源（food / note / exercise） |

---

## 🔌 API 端點總覽

所有端點皆在 `/v1` 前綴下，統一回傳 `ResponseSchema[T]`。

### 認證 `/auth`

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/login` | 帳號密碼登入（Turnstile 驗證，Web Cookie + Android JSON 雙模式） |
| POST | `/refresh` | 換發 Token（Web 讀 Cookie，Android 讀 body `refresh_token`） |
| POST | `/logout` | 登出（JTI 加入 Redis 黑名單，清除 Cookie） |
| GET | `/google/login` | 取得 Google OAuth 授權 URL（Web PKCE 流程） |
| POST | `/google/callback` | Google OAuth Callback（Web，code + state 換系統 JWT） |
| POST | `/google/android` | Android Google Sign-In（id_token 換系統 JWT） |
| POST | `/verify-email` | Email 驗證（點擊驗證信後呼叫） |
| POST | `/resend-verification` | 重送驗證信（Turnstile 驗證） |

### 使用者 `/users`

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/register` | 新帳號註冊（Turnstile 驗證，送驗證信） |
| GET | `/me` | 取得當前使用者資料 |
| PATCH | `/me` | 更新個人資料 |
| GET | `/modules` | 查看個人模組授權狀態清單 |
| POST | `/modules/{module_code}/apply` | 申請開通模組 |

### 管理員 `/admin`（需 `admin` 角色）

| 群組 | 說明 |
|---|---|
| `GET/POST/PATCH/DELETE /roles/` | 角色管理 |
| `GET/POST/PATCH/DELETE /modules/` | 系統模組管理 |
| `GET /users/` | 使用者列表 |
| `PATCH /users/{user_id}/status` | 啟用/停用帳號 |
| `GET/POST /users/{user_id}/modules/grant` | 授權模組 |
| `POST /users/{user_id}/modules/revoke` | 撤銷模組 |
| `GET /access-logs` | 模組授權變更記錄 |

### 飲食 `/diet-logs` / `/food-items`

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/diet-logs/` | 分頁查詢飲食日誌 |
| GET | `/diet-logs/summary` | 指定日期飲食摘要（各餐熱量、巨量）|
| POST | `/diet-logs/` | 新增單筆飲食記錄 |
| POST | `/diet-logs/batch` | 批次新增飲食記錄 |
| GET | `/diet-logs/analytics` | 飲食趨勢分析（區間統計） |
| GET | `/diet-logs/dashboard` | 每日飲食儀表板（跨體態 + TDEE 比較） |
| PATCH | `/diet-logs/{log_id}` | 修改飲食記錄 |
| DELETE | `/diet-logs/{log_id}` | 刪除飲食記錄 |
| GET | `/food-items/` | 搜尋食物（公開/私人/智慧 scope） |
| POST | `/food-items/` | 新增食物 |
| GET | `/food-items/{id}` | 取得食物詳情 |
| PATCH | `/food-items/{id}` | 修改食物 |
| DELETE | `/food-items/{id}` | 刪除食物 |

### 體態 `/body-metrics`

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/` | 分頁查詢體態紀錄 |
| GET | `/latest` | 取得最新一筆體態 |
| POST | `/` | 新增體態（自動計算 BMR / TDEE / 目標熱量） |
| PATCH | `/{log_id}` | 修改體態紀錄 |
| DELETE | `/{log_id}` | 刪除體態紀錄 |

### 健身 `/exercises` / `/workout-logs`

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/exercises/` | 搜尋運動項目（公開/私人） |
| POST | `/exercises/` | 新增運動項目 |
| GET/PATCH/DELETE | `/exercises/{id}` | 取得/修改/刪除運動項目 |
| GET | `/workout-logs/` | 分頁查詢訓練日誌 |
| POST | `/workout-logs/` | 新增訓練日誌（含組次） |
| GET | `/workout-logs/filters/metadata` | 取得可用篩選條件（曾用動作等） |
| POST | `/workout-logs/dashboard` | 訓練統計儀表板 |
| GET/PATCH/DELETE | `/workout-logs/{id}` | 取得/修改/刪除訓練日誌 |

### 筆記 `/notes`

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/notes/` | 取得自己的筆記（分頁） |
| POST | `/notes/` | 新增筆記 |
| GET/PATCH/DELETE | `/notes/{id}` | 取得/修改/刪除筆記 |
| GET | `/notes/public/` | 公開筆記列表 |
| GET | `/notes/public/{id}` | 取得公開筆記 |

### 財務 `/finance`

| 群組 | 端點 | 說明 |
|---|---|---|
| 帳戶 | `GET/POST /accounts/` · `GET/PATCH/DELETE /accounts/{id}` | 帳戶 CRUD |
| 分類 | `GET/POST /categories/` · `GET/PATCH/DELETE /categories/{id}` | 分類 CRUD |
| 預算 | `GET/POST /budgets/` · `GET/PATCH/DELETE /budgets/{id}` · `GET /budgets/summaries` · `GET /budgets/{id}/summary` | 預算 CRUD + 用量統計 |
| 目標 | `GET/POST /goals/` · `GET/PATCH/DELETE /goals/{id}` · `PATCH /goals/{id}/progress` | 儲蓄目標 CRUD + 進度更新 |
| 交易 | `GET/POST /transactions/` · `GET/PATCH/DELETE /transactions/{id}` | 交易 CRUD |
| 報表 | `GET /reports/monthly` · `GET /reports/trend` | 月報 + 趨勢分析 |
| 儀表板 | `GET /dashboard` | 財務整體儀表板 |

### 其他

| 路徑 | 說明 |
|---|---|
| `GET /insights/energy-balance` | 熱量平衡與體重推估分析（跨飲食 + 體態） |
| `GET /options/` | 全域靜態選項 |
| `GET /options/finance` | 財務相關靜態選項（帳戶類型、交易類型等） |
| `POST /files/upload` | 上傳圖片（JPEG / PNG / WebP） |
| `GET /files/` | 查詢自己的檔案列表 |
| `DELETE /files/{id}` | 刪除檔案 |
| `DELETE /files/purge-orphans` | 清除未綁定的孤立檔案 |
| `GET /files/public/{filename}` | 公開圖片存取 |

---

## 🔐 認證機制

```
Web：  HttpOnly Cookie（access_token + refresh_token，SameSite=Lax，Secure on prod）
Android：Authorization: Bearer <access_token> + body refresh_token 換證
```

- **Access Token**：HS256 JWT，payload 含 `role`、`active_modules`（模組鑑權無需 DB）
- **Refresh Token**：換證時從 DB 重查最新權限
- **Token 黑名單**：登出時將 JTI 寫入 Redis，即時失效
- **Google OAuth（Web）**：Authorization Code Flow + PKCE，`code_verifier` 存 Redis，TTL 5 分鐘
- **Google Sign-In（Android）**：Android SDK 取得 `id_token` → 後端 tokeninfo 驗證 `aud` = Web Client ID
- **Turnstile**：登入、註冊、重送驗證信皆需通過 Cloudflare Turnstile

---

## ⚡ 快速開始

### 前置需求

- [Docker](https://www.docker.com/)
- [uv](https://github.com/astral-sh/uv)

### 1. 安裝依賴

```bash
uv sync
```

### 2. 設定環境變數

```bash
cp .env.example .env
# 必填：SECRET_KEY、DATABASE__POSTGRES__*、DATABASE__REDIS__*
# 選填：OAUTH__GOOGLE__CLIENT_ID、RESEND__API_KEY、SENTRY__DSN 等
```

### 3. 啟動基礎設施

```bash
make db-up        # 啟動 PostgreSQL + Redis（Docker）
```

### 4. 執行資料庫遷移

```bash
make mig-up       # alembic upgrade head
```

### 5. 啟動開發伺服器

```bash
make run          # uvicorn --reload :8000
```

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

---

## 📝 開發指令

```bash
# 開發伺服器
make run

# Lint & Format
make lint              # ruff check --fix
make format            # ruff format

# 測試（自動載入 .env.test）
make test                              # 所有測試
make test-services                     # 單元測試（tests/services/）
make test-only f=tests/path/test.py    # 指定單一檔案
make test-cov                          # 含覆蓋率報告

# 資料庫遷移
make mig-gen m="描述"   # 自動產生遷移腳本 + ruff format
make mig-up             # 升級至最新
make mig-down           # 回退一版

# 基礎設施
make db-up              # 啟動容器
make db-down            # 停止容器
make db-clean           # 停止並刪除所有 Volume ⚠️
```

---

## 📦 新增 Feature 檢查清單

1. `app/features/<name>/models/<name>.py` — 繼承 `Base` + `TimestampMixin`，在 `app/models/__init__.py` 匯入
2. `app/features/<name>/schemas/<name>_schema.py` — Request/Response schemas 繼承 `AutoSchema`
3. `app/features/<name>/repositories/<name>_repo.py` — 繼承 `BaseRepository[Model]`
4. `app/features/<name>/services/<name>_service.py` — 注入 repo，寫入後 `await self.session.commit()`
5. `app/api/dependencies/repos.py` — 新增 `XxxRepoDep`
6. `app/api/dependencies/services.py` — 新增 `get_<name>_service` + `<Name>ServiceDep`
7. `app/api/v1/endpoints/<name>.py` — Router，使用 `Depends`
8. `app/api/v1/api.py` — 註冊 router

> 若需跨 feature 協調：
> - `app/use_cases/<domain>/<name>_use_case.py`
> - `app/api/dependencies/use_cases.py` 新增 `<Name>UseCaseDep`
> - Endpoint 改用 UseCase Dep

---

## 🔒 授權

MIT License
