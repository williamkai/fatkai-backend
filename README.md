# Fatkai API

**Fatkai** 是一個個人健康追蹤後端服務，提供飲食紀錄、體態追蹤、健身訓練、筆記管理等功能模組。

基於 **FastAPI + SQLAlchemy 2.0 Async + Feature-Oriented Architecture** 開發，追求清晰的層次分離與高維護性。

---

## 🛠️ 技術棧

| 類別 | 技術 |
|---|---|
| Language | Python 3.14+ |
| Web Framework | FastAPI |
| Database | PostgreSQL + SQLAlchemy 2.0 (Async) |
| Cache / Queue | Redis |
| Migrations | Alembic |
| Validation | Pydantic V2 |
| Package Manager | uv |
| Linter | Ruff |
| Email | Resend |
| CAPTCHA | Cloudflare Turnstile |
| Error Monitoring | Sentry |

---

## 🏗️ 專案架構

```
app/
├── api/
│   ├── v1/endpoints/     # Router（解析輸入、呼叫 service/use_case、包裝回應）
│   ├── v1/docs/          # API 文件字串（summary、responses），不放在 endpoint inline
│   └── dependencies/     # DI 注入（core / repos / services / use_cases / auth / permissions）
├── features/
│   ├── auth/             # 登入、登出、Token、Email 驗證
│   ├── user/             # 使用者管理、個人資料、模組授權
│   ├── nutrition/        # 食物資料庫、飲食紀錄
│   ├── health/           # 體態紀錄（體重、BMI、TDEE 計算）
│   ├── fitness/          # 運動項目庫、訓練日誌
│   ├── note/             # 個人筆記（支援內嵌圖片）
│   └── file/             # 檔案上傳管理（Infrastructure Feature）
├── use_cases/            # 跨 feature 協調邏輯
├── shared/               # 純工具（BaseRepository、AutoSchema、constants、security）
├── core/                 # Config、Exceptions、Bootstrap
├── database/             # DB Session、Base ORM、Redis
└── models/               # __init__.py 匯總所有 ORM models（供 Alembic 偵測）
```

### 請求流程

```
HTTP Request
  → Endpoint（解析輸入、驗證權限）
    → UseCase（跨 feature 協調）  ← 複雜跨域操作
    → Service（業務邏輯、commit 邊界）  ← 單一 feature 操作
      → Repository（SQL 存取，flush only）
        → Model（ORM）
  ← ResponseSchema[T]（統一回應格式）
```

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
# 修改 .env 中的 SECRET_KEY、資料庫密碼等設定
```

### 3. 啟動基礎設施

```bash
make db-up        # 啟動 PostgreSQL + Redis
```

### 4. 執行資料庫遷移

```bash
make mig-up       # alembic upgrade head
```

### 5. 啟動開發伺服器

```bash
make run          # uvicorn --reload on :8000
```

- **Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)

---

## 📝 開發指令

```bash
# 開發伺服器
make run

# Lint & Format
make lint         # ruff check --fix
make format       # ruff format

# 測試
make test                              # 所有測試
make test-services                     # 單元測試（tests/services/）
make test-only f=tests/path/test.py    # 指定測試檔案
make test-cov                          # 含覆蓋率報告

# 資料庫遷移
make mig-gen m="add_new_table"   # 產生遷移腳本
make mig-up                      # 升級至最新
make mig-down                    # 回退一版

# 基礎設施
make db-up        # 啟動容器
make db-down      # 停止容器
make db-clean     # 停止並刪除所有 Volume ⚠️
```

---

## 📦 新增功能模組

1. `app/features/<name>/models/<name>.py` — 繼承 `Base` + `TimestampMixin`，在 `app/models/__init__.py` 匯入
2. `app/features/<name>/schemas/<name>_schema.py` — Request/Response schemas 繼承 `AutoSchema`
3. `app/features/<name>/repositories/<name>_repo.py` — 繼承 `BaseRepository[Model]`
4. `app/features/<name>/services/<name>_service.py` — 注入 repo，寫入後 commit
5. `app/api/dependencies/repos.py` — 新增 `XxxRepoDep`
6. `app/api/dependencies/services.py` — 新增 `get_<name>_service` + `<Name>ServiceDep`
7. `app/api/v1/endpoints/<name>.py` — Router，使用 `Depends`
8. `app/api/v1/api.py` — 註冊 router

> 若需跨 feature 協調（需要其他 feature 資料）：
> - 新增 `app/use_cases/<domain>/<name>_use_case.py`
> - 在 `app/api/dependencies/use_cases.py` 新增對應 Dep
> - Endpoint 改用 `<Name>UseCaseDep`

---

## 🔒 授權

MIT License
