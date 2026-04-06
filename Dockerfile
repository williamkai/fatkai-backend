# --- 第一階段：Builder ---
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS builder

WORKDIR /app
COPY pyproject.toml uv.lock ./
# 依然建議使用 --frozen 確保版本鎖死
RUN uv sync --frozen --no-dev --no-install-project

# --- 第二階段：Runtime ---
# 建議明確指定 bookworm-slim 保持前後一致]
FROM python:3.14-slim-bookworm

# 1. 安裝執行期工具 (curl 用於健康檢查), [S8]]
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

# 2. 建立非 root 使用者提升安全性]
RUN groupadd -r appuser && useradd -r -g appuser -d /app appuser

WORKDIR /app

# 3. 設定環境變數
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 4. 搬運環境與程式碼，並修正權限]
COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --chown=appuser:appuser . .

# 5. 指定使用者]
USER appuser

# 6. 加入健康檢查]
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

EXPOSE 8000

# 啟動命令
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
