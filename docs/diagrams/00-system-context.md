# 第 0 層：系統全貌

來源檔案：`deploy/docker/docker-compose-deploy.yml`、`deploy/nginx/nginx.conf`、`deploy/scripts/entrypoint.sh`、`deploy/scripts/backup.sh`、`app/core/config.py`、`app/core/setup/lifespan.py`、`app/core/setup/monitoring.py`、`workers/image_toon/consumer.py`、`app/features/image_transform/result_consumer.py`。

## 1. 系統脈絡圖（C4 Level 1）

誰會用系統、系統依賴哪些外部服務。

```mermaid
flowchart LR
    user["使用者<br/>（瀏覽器／PWA）"]
    admin["管理員"]

    subgraph sys["Fatkai API 系統"]
        api["Fatkai API<br/>（FastAPI）"]
    end

    cf["Cloudflare<br/>Tunnel／TLS 終止"]
    resend["Resend<br/>寄送驗證信"]
    turnstile["Cloudflare Turnstile<br/>人機驗證 siteverify"]
    google["Google OAuth<br/>第三方登入"]
    webpush["瀏覽器推播服務<br/>FCM 等（Web Push／VAPID）"]
    sentry["Sentry<br/>錯誤監控（僅 production）"]
    gdrive["Google Drive<br/>異地備份（rclone）"]

    user --> cf
    admin --> cf
    cf --> api
    api -->|寄信| resend
    api -->|驗證 token| turnstile
    api -->|換 token／取使用者資料| google
    api -->|推播通知| webpush
    api -->|回報例外| sentry
    api -.->|每日 02:00 備份 DB 與 uploads| gdrive
```

> 備份實際由獨立的 `backup` 容器執行，這裡以虛線表示它是系統對外的附帶流程。

## 2. 容器圖（C4 Level 2）

部署時實際有哪些容器、彼此怎麼連。所有容器在同一個 Docker 網路 `fastapi_net`。

```mermaid
flowchart TB
    cf["Cloudflare<br/>（Tunnel，終止 TLS）"]

    subgraph host["家用伺服器（Docker Compose）"]
        nginx["nginx<br/>埠 127.0.0.1:8080→80<br/>路由、限制上傳大小、直接提供靜態檔"]
        backend["backend<br/>FastAPI／uvicorn 4 workers<br/>埠 8000"]
        db[("PostgreSQL 18")]
        redis[("Redis 7<br/>需密碼")]
        worker["image_toon worker<br/>（profile: workers，選用）<br/>Stable Diffusion 圖片卡通化"]
        backup["backup<br/>cron 每日 02:00（台灣時間）"]
        uploads[["uploads 目錄<br/>（host volume）"]]
        models[["models 目錄<br/>（唯讀，管理員手動放模型）"]]
    end

    cf -->|X-Forwarded-Proto: https<br/>CF-Connecting-IP| nginx
    nginx -->|一般 API／WebSocket 反向代理| backend
    nginx -->|"/v1/files/public/ 直接讀檔"| uploads

    backend --> db
    backend --> redis
    backend <-->|讀寫上傳檔| uploads

    backend -->|"XADD 任務（Redis Stream）"| redis
    redis -->|"XREADGROUP 任務"| worker
    worker -->|"XADD 結果／死信"| redis
    redis -->|"XREADGROUP 結果<br/>ImageTransformResultConsumer"| backend
    worker <-->|讀原圖、寫結果圖| uploads
    worker -->|唯讀| models

    backup -->|pg_dump| db
    backup -->|唯讀| uploads
    backup -->|rclone| gdrive["Google Drive"]
```

重點：

- **worker 只連 Redis**，不帶 DB 密碼與 JWT secret（見 compose 註解），這是刻意的權限隔離。
- API 與 worker 之間**不直接呼叫**，透過 Redis Stream 非同步溝通；worker 沒啟動時，任務會留在 Stream，啟動後接續處理。
- API 收到 worker 的結果後會重新驗證檔名與檔頭，不直接信任 worker。
- nginx 對不同路徑有不同的上傳上限（一般 API 1 MB，檔案上傳 50 MB），詳見 `deploy/nginx/nginx.conf`。

## 3. 啟動順序

從容器啟動到能接請求的流程。

```mermaid
sequenceDiagram
    autonumber
    participant EP as entrypoint.sh
    participant AL as Alembic
    participant UV as uvicorn（4 workers）
    participant F as create_app()
    participant LS as lifespan
    participant PG as PostgreSQL
    participant R as Redis

    EP->>AL: alembic upgrade head
    AL->>PG: 執行遷移
    EP->>UV: exec uvicorn app.main:app
    UV->>F: 建立應用程式
    F->>F: init_monitoring()（loguru／Sentry）
    F->>F: init_middlewares()（CORS、no-cache）
    F->>F: register_exception_handlers()
    F->>F: init_system_routes() 與 include_router(/v1)
    UV->>LS: 進入 lifespan
    LS->>PG: init_databases()（建立連線池）
    LS->>R: init_databases()（建立 Redis 連線池）
    LS->>PG: init_system_data()（系統初始資料）
    LS->>R: sync_module_availability()<br/>依 DB 重建模組停用集合
    LS->>LS: start_realtime_subscribers()<br/>（Redis Pub/Sub → WebSocket）
    LS->>LS: ImageTransformResultConsumer.start()<br/>（若 result_consumer_enabled）
    Note over LS: yield：開始接受請求
    Note over LS: 關閉時反向：停止 subscriber 與 consumer，再 close_databases()
```

> 每個 uvicorn worker process 各自執行一次 lifespan，所以「單一 worker 記憶體內」的東西（例如 `connection_manager`）每個 process 各有一份；跨 worker 的廣播要靠 Redis Pub/Sub。這點會在第 5 層「橫切關注點」再詳述。

## 4. 環境設定的分區

`Settings` 依主題分區（`app/core/config.py`），可以對照上面各容器與外部服務：

| 設定區塊 | 對應 |
|---|---|
| `DATABASE.postgres` / `DATABASE.redis` | PostgreSQL、Redis |
| `RESEND` | Resend 寄信；production 必填 |
| `TURNSTILE_*` | Turnstile；啟用時必須有 secret key |
| `OAUTH.google` | Google 登入 |
| `VAPID` | Web Push；未設定時推播會拋 `NotificationNotConfiguredError` |
| `SENTRY` | 只在 production 且有 DSN 時啟用 |
| `IMAGE_TRANSFORM` | API 端結果 consumer 開關（測試模式關閉） |
| `REALTIME` | 單一 worker 的 WebSocket 連線上限 |
| `RATE_LIMIT` | 速率限制（Redis） |
| `TRUST_CLOUDFLARE_IP` | 是否信任 `CF-Connecting-IP` |
