# 圖片卡通化 worker；build context 為 repo 根目錄（需要根目錄的 pyproject.toml 與 uv.lock）：
#   docker build -f workers/image_toon/Dockerfile .
# 檔案範圍由同目錄的 Dockerfile.dockerignore 控制（BuildKit 會優先使用它，而非根目錄 .dockerignore）

# --- 第一階段：Builder ---
# digest 與根目錄 API Dockerfile 相同；升級時兩邊一起更新
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim@sha256:7cf77f594be8042dab6daa9fe326f90962252268b4f120a7f5dccce4d947e6c1 AS builder

WORKDIR /app
COPY pyproject.toml uv.lock ./
# 只安裝 image-toon group，不含 FastAPI、SQLAlchemy 等 API 依賴
RUN uv sync --locked --only-group image-toon --no-install-project

# --- 第二階段：Runtime ---
FROM python:3.14-slim-bookworm@sha256:86f975aca15cf04a40b399eebede9aea7c82eae084d1f1a0a6ef6bcaae871a30

# 固定 uid/gid 999：與 API 容器的 appuser（同一個 base image 的第一個系統帳號）相同，
# 兩者共用 uploads 目錄，uid 不一致時 worker 會無法寫入結果圖
RUN groupadd -r -g 999 workeruser && useradd -r -u 999 -g workeruser -d /app workeruser

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Hugging Face 快取掛載點；named volume 第一次建立時會沿用此目錄的擁有者，worker 才能寫入
RUN mkdir -p /cache/huggingface && chown workeruser:workeruser /cache/huggingface

COPY --from=builder --chown=workeruser:workeruser /app/.venv /app/.venv
COPY --chown=workeruser:workeruser workers/__init__.py /app/workers/__init__.py
COPY --chown=workeruser:workeruser workers/image_toon/ /app/workers/image_toon/

USER workeruser

# 沒有 HTTP port；主迴圈每次 XREADGROUP 前會更新 heartbeat 檔，超過 60 秒未更新視為卡住
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, sys, time; sys.exit(time.time() - os.path.getmtime('/tmp/image_toon_heartbeat') > 60)"

CMD ["python", "-m", "workers.image_toon.main"]
