# Fatkai API

個人健康、財務與生活管理平台 **Kai Studio** 的後端。個人獨立開發，從需求、資料模型、API、測試到部署一手包辦，目前已經上線，也是我自己在用的工具。

- 線上網站：<https://fatkai.idv.tw>
- 前端 repo：[fatkai-frontend](https://github.com/williamkai/fatkai-frontend)（Vue 3 + TypeScript PWA）

功能涵蓋飲食紀錄、體態數據、健身紀錄、教練工具、筆記與留言、聊天室、推播通知、人生計算器、約會邀請、圖片轉換、檔案上傳與財務記帳；Web 前端透過 HttpOnly Cookie 進行驗證。

## 專案亮點

- **分層清楚的 Feature-Oriented Architecture**：Endpoint → Service／Use Case → Repository 職責分離，跨 feature 的協調集中在 Use Case，每個寫入請求只有一次 commit。規範寫在 [`AGENTS.md`](AGENTS.md)，重要的架構決策記錄在 17 份 [ADR](docs/adr/)。
- **完整的自動化測試**：約 3,900 個測試，涵蓋單元測試、Service 整合測試與 API E2E；整合測試使用真實的 PostgreSQL 與 Redis，每個案例在獨立 transaction 中執行後回滾。Pyright 型別檢查涵蓋 `app/` 與全部測試。
- **安全的身分驗證**：JWT 只放在 HttpOnly Cookie，refresh token 輪替；Redis 撤銷清單與 permission epoch 讓權限變更立即生效。Google OAuth 使用 PKCE，登入與註冊有 Cloudflare Turnstile 和 rate limit。
- **即時與背景處理**：聊天室使用 WebSocket，跨 worker 以 Redis Pub/Sub 廣播；Web Push 支援多裝置推播；圖片轉換交給獨立 Worker，透過 Redis Streams 取得 Job，在 CPU 上執行 Stable Diffusion 1.5。
- **支援前端離線同步**：提供游標分頁的同步 API，寫入以 `client_uuid` 保證冪等，讓前端 PWA 離線記錄後能安全補送。
- **數值精度**：金額與營養素的業務計算全程使用 Decimal，資料庫欄位使用 Numeric。
- **自動化部署**：推送版本 tag 後，GitHub Actions 先跑 CI（Ruff、Pyright、全部測試），再建置 Docker image 推到 GHCR，透過 Cloudflare Access SSH 部署到家用伺服器的 Docker Compose。
- **可視化文件**：[`docs/diagrams/`](docs/diagrams/) 有系統全貌、分層架構、ER 圖與各 feature 的流程圖，全部以 Mermaid 撰寫。

## 技術棧

| 類別 | 技術 |
|---|---|
| 語言 | Python 3.14+ |
| Web 框架 | FastAPI |
| ORM 與資料庫 | SQLAlchemy 2.0 async、PostgreSQL、asyncpg |
| 快取與暫存狀態 | Redis |
| 驗證 | Pydantic v2 |
| Migration | Alembic |
| 套件管理 | uv |
| 品質工具 | Ruff、Pyright、pytest |
| 身分驗證 | JWT HS256、Google OAuth2 PKCE |
| 背景處理 | 獨立 Worker（`workers/image_toon`），透過 Redis Streams 取 Job；圖片轉換使用 Stable Diffusion 1.5（CPU），重型依賴放在 uv 的 `image-toon` 群組 |
| 外部服務 | Resend、Cloudflare Turnstile、Sentry |
| 檔案儲存 | 本機 `UPLOAD_DIR`，可替換成其他實作，封裝在 File feature 底下 |

## 架構

本專案採用 Feature-Oriented Architecture，HTTP、商業邏輯、持久化三層職責分開：

```text
HTTP Request
  -> Endpoint
    -> Service              # 單一 feature 的商業邏輯
    -> Use Case             # 多步驟或跨 feature 的協調
      -> Repository         # SQL 存取；只 flush
        -> ORM Model
  <- ResponseSchema[T]
```

```text
app/
├── api/
│   ├── v1/endpoints/       # 路由解析、依賴注入、回應包裝
│   ├── v1/docs/            # OpenAPI 摘要與回應 metadata
│   └── dependencies/       # provider 與權限守衛
├── features/
│   ├── auth/               # 身分與驗證流程
│   ├── user/               # User、個人資料、Role、Module 權限
│   ├── nutrition/          # FoodItem 與 DietLog
│   ├── health/             # BodyMetric 與 TDEE
│   ├── fitness/            # Exercise 與 Workout Log
│   ├── coaching/           # Coaching Relationship 與訓練安排
│   ├── note/                # 筆記與附件（含留言）
│   ├── chat/               # 多人聊天室與即時訊息
│   ├── notification/       # Web Push 訂閱與跨裝置推播
│   ├── life_calculator/    # 人生剩餘時間視覺化與人生目標
│   ├── date_invite/        # 約會邀請任務、訪客回覆與定案
│   ├── finance/            # 帳戶、分類、預算、目標、交易
│   ├── image_transform/    # Style、Image Transform Job 與 Worker 協作
│   └── file/               # 檔案管理的基礎設施 feature
├── use_cases/              # 跨 feature 的協調
├── shared/                 # 純工具函式、常數、schema、型別
├── core/                   # 設定、例外、啟動流程、app factory
├── database/               # PostgreSQL session、ORM base、Redis
└── models/                 # 供 Alembic 使用的 ORM 匯入彙整
```

關鍵依賴規則：

- 商業 feature 的 Service 之間不可水平依賴另一個商業 feature 的 Service。
- 跨 feature 的工作要放在 `app/use_cases/`。
- 單一 feature 內的複雜多步驟工作要放在 `app/features/<name>/use_cases/`。
- Repository 只 flush，不 commit。
- 一般 Service 的寫入操作 commit 一次；多步驟 Use Case 負責唯一的最終 commit。
- `file/` 是唯一允許任何 Service 直接注入的基礎設施 feature。
- Model 關聯一律用 `lazy="raise"`；由 repository 明確選擇 loader。

完整的工程規範與範例在 [`AGENTS.md`](AGENTS.md)。

## 領域能力

| 能力 | 主要概念 |
|---|---|
| 身分與權限 | User、Role、Module、permission epoch、token 輪替 |
| 飲食 | 公開／私人 FoodItem、建立即分支與 Fork-on-Log 兩種 Fork 時機、DietLog Snapshot |
| 健康 | BodyMetric、BMR、TDEE、熱量目標 |
| 健身 | 公開／私人 Exercise、Workout Session 與 Set |
| 教練工具 | Coaching Invitation、Coaching Relationship、Training Template／Program／Override |
| 筆記 | 私人、個人檔案、公開三種可見度，含附件與留言 |
| 聊天室 | 多人房間、Owner／成員／封鎖、WebSocket 即時訊息，跨 Worker 用 Redis Pub/Sub 廣播 |
| 推播通知 | Web Push 訂閱、多裝置併發推播、逾時與失效訂閱清理 |
| 人生計算器 | 追蹤對象（自己／家人）剩餘壽命視覺化、可量化的人生目標 |
| 約會邀請 | Host 建立候選地點與時段、訪客免帳號靠 token 回覆、定案與 RSVP |
| 財務 | 資產／負債帳戶、子帳戶、交易、分類、預算、連結目標 |
| 圖片轉換 | 後台管理的 Style、使用者可調整的 Generation Params、非同步 Job 與 Worker、Trial Run、Model Inventory |
| 檔案 | 上傳生命週期、筆記附件、孤兒檔案管理 |

正式網域用語定義在 [`CONTEXT.md`](CONTEXT.md)，架構決策在 [`docs/adr/`](docs/adr/)。

**Fork 機制小補充**：食物庫／動作庫是所有使用者共筆維護的公開 wiki。除了既有的 Fork-on-Log（透過飲食/健身紀錄第一次引用公開項目時自動 fork），`POST /v1/food-items/`／`POST /v1/exercises/` 手打全新項目時也會立即自動 fork 一份給建立者自己。名稱、營養等一般欄位不受後續 Wiki 編輯影響；Catalog Representative Image 是明確的共享例外，仍依 known-design §35 同步，不能視為歷史 Snapshot。

## 驗證機制

```text
Web：HttpOnly 的 access_token 與 refresh_token Cookie
```

- `AccessTokenCookie` 只讀取 `access_token` 這個 HttpOnly Cookie，不接受 `Authorization` header。
- Access token 內含 Role、已啟用的 Module、permission epoch，Module 權限守衛因此不用查資料庫。
- Redis 儲存 JTI 撤銷清單、permission epoch、OAuth state、email 驗證 state、rate-limit state。
- Refresh 時會重新載入使用者當下的權限，才核發新 token。
- Web 版 Google OAuth 使用帶 PKCE 的 Authorization Code 流程。
- 登入、註冊、重寄驗證信流程都套用 Cloudflare Turnstile。

授權機制的設計決策見 [ADR-0001](docs/adr/0001-module-access-in-jwt-with-redis-reauth.md) 與 [ADR-0004](docs/adr/0004-httponly-cookie-authentication.md)。

## 快速開始

前置需求：

- [Docker](https://www.docker.com/)
- [uv](https://docs.astral.sh/uv/)
- Python 3.14+

安裝相依套件並設定環境變數：

```bash
uv sync
cp .env.example .env
```

至少要設定 `SECRET_KEY`、`DATABASE__POSTGRES__*`、`DATABASE__REDIS__*`；本機開發未申請 Cloudflare Turnstile 時，另須設定 `TURNSTILE_ENABLED=false`（預設啟用且要求 `TURNSTILE_SECRET_KEY`，缺少會在啟動時失敗）。Google OAuth、Resend、Sentry 相關設定只在要用到對應整合時才需要。

啟動基礎設施、跑 migration、啟動開發伺服器：

```bash
make dk-up
make db-up
make run
```

- Swagger UI：<http://localhost:8000/docs>
- ReDoc：<http://localhost:8000/redoc>
- Health endpoint：<http://localhost:8000/health>

## 開發指令

```bash
# 應用程式
make run
make run-workers
make typecheck-workers   # 需 image-toon 群組，首次會下載 CPU 版 torch；Worker 或其依賴有變動時發版前手動執行

# 品質檢查
make lint
make format
make typecheck

# 測試；Makefile 會載入 .env.test
make test
make test-services
make test-only f=tests/path/to/test_file.py
make test-cov

# 資料庫 migration
make db-mig m="add_new_table"   # 自動產生遷移腳本
make db-up                      # 升級至最新版
make db-down                    # 降級回上一個版本（會執行 downgrade，可能刪除資料表）
make db-status

# 基礎設施（Docker 容器）
make dk-up
make dk-down
make dk-clean
```

測試一律透過 `make test*` 指令執行，不要直接呼叫 pytest。`make dk-clean` 會移除資料庫 volume。

## 文件索引

| 用途 | 來源 |
|---|---|
| 工程規範（同時作為 AI agent 的指引） | [`AGENTS.md`](AGENTS.md) |
| 正式網域用語 | [`CONTEXT.md`](CONTEXT.md) |
| 架構決策 | [`docs/adr/`](docs/adr/) |
| 圖片轉換設計 | [ADR-0008](docs/adr/0008-background-workers-via-redis-streams.md)、[ADR-0009](docs/adr/0009-image-transform-styles-in-database.md) |
| 架構圖（依賴、ER、各 feature） | [`docs/diagrams/`](docs/diagrams/) |
| 整合測試架構 | [`integration-test-architecture.md`](docs/testing/integration-test-architecture.md) |
| OpenAPI 契約文字 | `app/api/v1/docs/` 與執行中的 `/docs` UI |

功能實際行為以 `app/features/<name>/`、`app/use_cases/`、測試與 OpenAPI 文件為準。這份 README 只維持總覽層級，不要在這裡重複 endpoint 或資料表的完整契約。

## License

[MIT](LICENSE)
