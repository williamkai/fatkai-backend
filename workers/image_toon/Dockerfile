# 圖片卡通化 worker；build context 為 repo 根目錄（需要根目錄的 pyproject.toml 與 uv.lock）：
#   docker build -f workers/image_toon/Dockerfile .
# 檔案範圍由同目錄的 Dockerfile.dockerignore 控制（BuildKit 會優先使用它，而非根目錄 .dockerignore）

# --- 第一階段：Builder ---
# digest 與根目錄 API Dockerfile 相同；升級時兩邊一起更新
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim@sha256:7cf77f594be8042dab6daa9fe326f90962252268b4f120a7f5dccce4d947e6c1 AS builder

WORKDIR /app
COPY pyproject.toml uv.lock ./
# 只安裝 image-toon group，不含 FastAPI、SQLAlchemy 等 API 依賴
RUN uv sync --frozen --only-group image-toon --no-install-project

# --- 第二階段：Runtime ---
FROM python:3.14-slim-bookworm@sha256:86f975aca15cf04a40b399eebede9aea7c82eae084d1f1a0a6ef6bcaae871a30

RUN groupadd -r workeruser && useradd -r -g workeruser -d /app workeruser

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=builder --chown=workeruser:workeruser /app/.venv /app/.venv
COPY --chown=workeruser:workeruser workers/__init__.py /app/workers/__init__.py
COPY --chown=workeruser:workeruser workers/image_toon/ /app/workers/image_toon/

USER workeruser

# 沒有 HTTP port；主迴圈每次 XREADGROUP 前會更新 heartbeat 檔，超過 60 秒未更新視為卡住
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, sys, time; sys.exit(time.time() - os.path.getmtime('/tmp/image_toon_heartbeat') > 60)"

CMD ["python", "-m", "workers.image_toon.main"]
