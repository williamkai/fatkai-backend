# FastAPI Enterprise Template (Async + Clean Architecture)

這是一個基於 **FastAPI**、**SQLAlchemy 2.0 (Async)** 與 **Service-Repository Pattern** 的現代化後端模板。
專為追求 **極致開發規範**、**高維護性** 與 **Pythonic** 風格的團隊設計。

## 🚀 核心設計哲學 (Philosophy)

我們嚴格遵守 **「職責分離」** 與 **「依賴注入」**，拒絕義大利麵式代碼：

1.  **嚴格分層 (Strict Layering)**：
    * 禁止 Router 直接呼叫 Repository。
    * 依賴流向：`API (Router)` ➔ `Service (Business Logic)` ➔ `Repository (Data Access)` ➔ `Database`。
2.  **依賴注入 (Dependency Injection)**：
    * 全面使用 FastAPI `Depends` 進行依賴管理 (`dependencies.py`)，確保單元測試容易撰寫。
3.  **現代化 Python (Modern Python)**：
    * 使用 Python 3.12+ 新泛型語法 (`class Name[T]`)。
    * 全面異步化 (`async/await`)。
    * 使用 `uv` 進行極速套件管理。
4.  **統一規範 (Standardization)**：
    * **Schema**: 所有 Pydantic 模型繼承 `AutoSchema`，自動處理 ORM 轉換與資料清洗。
    * **Response**: 統一回傳 `ResponseSchema` 格式 (`code`, `message`, `data`)。
    * **Exception**: 強制使用自定義錯誤類別 (如 `AuthenticationError`)，並符合 B904 規範。

## 🛠️ 技術棧 (Tech Stack)

* **Language**: Python 3.14+
* **Web Framework**: FastAPI
* **Database**: PostgreSQL + SQLAlchemy 2.0 (Async)
* **Migrations**: Alembic
* **Validation**: Pydantic V2
* **Package Manager**: uv
* **Linter**: Ruff
* **Documentation**: Swagger UI (OpenAPI 3.1) / ReDoc

---

## 🏗️ 專案架構 (Architecture)

```text
app/
├── api/                 # 介面層 (Interface Layer)
│   ├── v1/endpoints/    # 定義路由 (Router)
│   └── dependencies.py  # 依賴注入工廠 (DI Container)
├── services/            # 業務邏輯層 (Service Layer)
│   └── *_service.py     # 純粹的 Python 邏輯，不含 SQL
├── repositories/        # 資料存取層 (Repository Layer)
│   ├── base.py          # 通用 CRUD 泛型倉庫
│   └── *_repo.py        # 特定 Model 的 SQL 操作
├── models/              # 資料庫模型 (SQLAlchemy ORM)
├── schemas/             # 資料傳輸物件 (Pydantic DTO)
│   ├── base.py          # AutoSchema 基底
│   └── response.py      # 統一回應格式
├── core/                # 核心設定 (Config, Security, Exceptions)
└── main.py              # 程式進入點
```

---

## ⚡ 快速開始 (Quick Start)

### 1. 環境準備
請確保已安裝 [Docker](https://www.docker.com/) 和 [uv](https://github.com/astral-sh/uv)。

```bash
# 安裝依賴
uv sync
```

### 2. 啟動基礎設施 (DB & Redis)
```bash
docker-compose up -d
```

### 3. 設定環境變數
建立 `.env` 檔案並設定 `SECRET_KEY`：

```bash
cp .env.example .env
# 務必修改 .env 中的 SECRET_KEY 與資料庫密碼
```

### 4. 資料庫初始化
系統內建 **Bootstrap** 機制，啟動時會自動建立：
* 預設角色 (`admin`, `user`)
* 超級管理員 (帳號: `admin` / 密碼: 請見 `.env`)

執行資料庫遷移：
```bash
# 寫入資料庫表結構
uv run alembic upgrade head
```

### 5. 啟動伺服器
```bash
# 開發模式 (Hot Reload enabled)
uv run python -m app.main
# 或
uv run uvicorn app.main:app --reload
```

* **Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
* **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)

---

## 📝 開發指南 (Development Guide)

假設你要新增一個「文章管理 (Article)」功能，請依序執行：

### Step 1: Model (資料庫層)
在 `app/models/article.py` 繼承 `Base` 與 `TimestampMixin`。
> ⚠️ 記得在 `app/models/__init__.py` 匯入，Alembic 才抓得到！

### Step 2: Schema (傳輸層)
在 `app/schemas/article.py` 定義 Pydantic 模型。
* **Request**: 繼承 `AutoSchema` (如 `ArticleCreate`)。
* **Response**: 繼承 `AutoSchema` (如 `ArticleRead`)。

### Step 3: Repository (存取層)
在 `app/repositories/article_repo.py` 繼承 `BaseRepository[Article]`。
* 通常只需繼承即可獲得 CRUD 功能。
* 若有複雜查詢，在此撰寫原生 SQL (`select(...)`)。

### Step 4: Service (業務層)
在 `app/services/article_service.py` 撰寫邏輯。
* 透過 `__init__` 注入 `ArticleRepository`。
* 負責處理權限檢查、資料驗證、呼叫 Repo。
* 錯誤時使用 `raise types.NotFoundError(...)`。

### Step 5: Dependency & API (介面層)
1.  **Dependencies**: 在 `app/api/dependencies.py` 新增 `get_article_service`。
2.  **Endpoint**: 在 `app/api/v1/endpoints/article.py` 使用 `Depends(get_article_service)`。
3.  **Router**: 在 `app/api/v1/api.py` 註冊路由。

---

## 📦 資料庫遷移指令 (Alembic)

* **產生遷移檔 (修改 Model 後執行)**：
    ```bash
    uv run alembic revision --autogenerate -m "add article table"
    ```
* **執行遷移 (同步到 DB)**：
    ```bash
    uv run alembic upgrade head
    ```

## 🔍 程式碼品質 (Code Quality)

本專案配置了嚴格的 `Ruff` 規則 (`pyproject.toml`)。提交代碼前請執行：

```bash
# 檢查並自動修復
uv run ruff check --fix .
uv run ruff format .
```

---

## 🔒 授權 (License)
This project is licensed under the MIT License.