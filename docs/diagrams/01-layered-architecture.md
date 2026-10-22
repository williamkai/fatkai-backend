# 第 1 層：程式分層與依賴規則

來源檔案：`AGENTS.md`（架構與交易規則）、`app/api/dependencies/`（`__init__.py`、`providers/`、`guards/`）、`app/api/v1/endpoints/note/note.py`（Endpoint 實例）、`app/features/auth/services/`、`app/models/__init__.py`。

## 1. 請求流經的分層

一個 HTTP 請求由上往下經過各層，回應由下往上包成 `ResponseSchema[T]`。

```mermaid
flowchart TB
    req["HTTP 請求"]

    subgraph api["app/api/：入口層"]
        ep["Endpoint<br/>解析已驗證的 Pydantic 輸入、呼叫一個 Service／Use Case、包成 ResponseSchema"]
        docs["docs/：OpenAPI 說明文字"]
        dep["dependencies/<br/>providers（組裝）＋ guards（攔截）"]
    end

    subgraph biz["業務層"]
        svc["Service<br/>單一 feature 的業務邏輯"]
        uc["Use Case<br/>多步驟／跨 feature 協調"]
    end

    subgraph data["資料層"]
        repo["Repository<br/>只做 SQL，只 flush 不 commit"]
        model["Model<br/>SQLAlchemy 2.0 Mapped"]
    end

    pg[("PostgreSQL")]
    rd[("Redis")]

    req --> ep
    ep -.->|注入依賴| dep
    ep -.->|OpenAPI 文字| docs
    ep --> svc
    ep --> uc
    uc --> svc
    svc --> repo
    uc --> repo
    repo --> model
    model --> pg
    svc -.->|token 黑名單、權限 epoch、OTP、rate limit| rd
```

- Endpoint 預設注入 `CurrentUser`；不注入代表公開路由。
- `/admin/` 路由必須用 `CurrentSuperUser` 保護。
- Use Case 可以直接使用 Repository（讀取聚合），也可以呼叫 Service 的 `_..._uncommitted` 方法（寫入編排）。

## 2. 目錄與職責對照

```text
app/
├── api/v1/endpoints/      入口：解析輸入、呼叫 Service／Use Case、包裝回應
├── api/v1/docs/           OpenAPI 摘要、描述、回應字典
├── api/dependencies/      providers/（DI 組裝）、guards/（認證、權限、限流）
├── features/<feature>/    models、repositories、schemas、services、（選用）use_cases
├── features/file/         唯一可被其他 Service 注入的 Infrastructure Feature
├── use_cases/<domain>/    跨 feature 協調與聚合 DTO
├── shared/                純工具，不含業務邏輯
├── core/                  設定、例外、啟動、工廠
├── database/              session、ORM Base、Redis
└── models/__init__.py     匯聚所有 ORM model 供 Alembic 掃描
```

目前 `app/features/` 下有 14 個 feature 目錄：auth、chat、coaching、date_invite、file、finance、fitness、health、image_transform、life_calculator、note、notification、nutrition、user。

## 3. Feature 之間的依賴規則

實線是允許的依賴；圖中沒有出現的箭頭就是禁止。

```mermaid
flowchart LR
    subgraph root["app/use_cases/（跨 feature 協調）"]
        ruc["Root Use Case"]
    end

    subgraph fa["feature A（例：note）"]
        sa["Service A"]
        ra["Repository A"]
        ma["Model A"]
    end

    subgraph fb["feature B（例：finance）"]
        sb["Service B"]
        rb["Repository B"]
        mb["Model B"]
    end

    subgraph fe["file（Infrastructure Feature）"]
        fs["FileService"]
    end

    subgraph fu["user（Shared Kernel）"]
        um["User Model"]
    end

    subgraph fauth["auth"]
        as["AuthService"]
        ur["UserRepository（user）"]
    end

    ruc --> sa
    ruc --> sb
    sa -->|允許| fs
    sb -->|允許| fs
    sa --> ra
    sb --> rb
    ra --> ma
    rb --> mb
    ma -.->|外鍵，TYPE_CHECKING 引用型別| um
    mb -.->|外鍵，TYPE_CHECKING 引用型別| um
    as -->|唯一被允許直接依賴 user| ur
    ur --> um

    sa -. "❌ 禁止水平依賴" .- sb
```

| 層 | 跨 feature 規則 |
|---|---|
| Model | 外鍵允許；型別引用要用 `TYPE_CHECKING` 保護 |
| Repository | 盡量不引用其他 feature，除非 JOIN 無可避免 |
| Service | **禁止**依賴其他業務 feature 的 Service；唯一例外是 `FileService` |
| 協調 | 單一 feature 內用 `features/<name>/use_cases/`；跨 feature 用根目錄 `use_cases/` |
| user | Shared Kernel（被外鍵引用）；只有 `auth` 可以直接依賴 user 的 model 與 repository |

## 4. 依賴注入的組裝流程

`app/api/dependencies/` 分成兩區，依賴方向固定為 **guards → providers**，反過來不行。

```mermaid
flowchart TB
    subgraph guards["guards/（攔截）"]
        g1["auth.py<br/>AccessTokenCookie、CurrentUser、CurrentSuperUser"]
        g2["permissions.py<br/>require_module(...)"]
        g3["rate_limit.py<br/>各種 RateLimitDep"]
    end

    subgraph providers["providers/（組裝）"]
        p0["core.py<br/>DBSessionDep、RedisDep、ConnectionManagerDep"]
        p1["repos.py<br/>get_repo(RepoClass) → XxxRepoDep"]
        p2["services.py<br/>XxxServiceDep（注入所需 Repo、Redis、FileService）"]
        p3["use_cases.py<br/>XxxUseCaseDep（注入 AsyncSession、Repo、Service）"]
    end

    init["dependencies/__init__.py<br/>統一對外匯出"]
    endpoint["Endpoint"]

    p0 --> p1
    p1 --> p2
    p1 --> p3
    p2 --> p3
    guards --> providers
    providers --> init
    guards --> init
    init --> endpoint
```

Endpoint 只從 `app.api.dependencies` 匯入，不直接碰 `providers/` 內部（見 `app/api/dependencies/__init__.py` 開頭的規則說明）。

## 5. 交易（commit）由誰負責

一個寫入型 API 請求**最多只有一次最終 `commit()`**。

### 5.1 單一 Service 寫入

```mermaid
sequenceDiagram
    autonumber
    participant EP as Endpoint
    participant S as Service
    participant R as Repository
    participant DB as PostgreSQL

    EP->>S: 公開寫入方法
    S->>S: 驗證與業務規則
    S->>R: 建立／更新
    R->>DB: flush（不 commit）
    S->>DB: commit（唯一一次）
    S-->>EP: 回傳 DTO
    Note over EP,DB: 若中途拋例外，get_db() 收尾時 rollback
```

### 5.2 多步驟寫入 Use Case

```mermaid
sequenceDiagram
    autonumber
    participant EP as Endpoint
    participant U as Use Case
    participant S1 as Service A
    participant S2 as Service B
    participant DB as PostgreSQL

    EP->>U: execute(...)
    U->>U: 先做完所有驗證與前置檢查
    U->>S1: _..._uncommitted(...)
    S1->>DB: flush
    S1-->>U: 回傳 ORM 物件
    U->>S2: _..._uncommitted(...)
    S2->>DB: flush
    S2-->>U: 回傳 ORM 物件
    U->>DB: commit（唯一一次）
    U-->>EP: 回傳 DTO
```

規則摘要：

| 路徑 | commit 由誰做 |
|---|---|
| Endpoint → 單一公開 Service 寫入 | Service，最後一次 |
| 讀取或純聚合 | 不需要顯式 commit |
| 多步驟寫入 Use Case | Use Case，所有前置檢查與 flush 之後一次 |
| Repository | **永遠不 commit**，只 flush |
| `get_db()` | 保險機制；已 commit 時為 no-op，發生例外時 rollback |

Use Case 不可以呼叫多個各自 commit 的公開 Service 寫入方法；要組合時改用 `_..._uncommitted` 私有方法，避免為了繞過 commit 而複製業務規則。

## 6. 專案裡對應的實例

| 概念 | 實例 |
|---|---|
| 單一 feature 的 Service | `NoteService`（`app/features/note/services/`），由 `app/api/v1/endpoints/note/note.py` 透過 `NoteServiceDep` 使用 |
| Feature 內的 Use Case | `SocialLoginUseCase`、`CompleteRegistrationUseCase`（`app/features/auth/use_cases/`） |
| 跨 feature 的 Use Case | `GetDailyDashboardUseCase`、`CommentUseCase`（`app/use_cases/`） |
| Infrastructure Feature | `file`（`FileService`） |
| Shared Kernel | `user` |
| 對外部服務的轉接 | `ResendEmailSender`（`app/features/auth/services/`，滿足 `VerificationEmailSender` Protocol） |
| Router 層級的模組守衛 | `APIRouter(dependencies=[Depends(require_module(ModuleCode.NOTE))])` |
