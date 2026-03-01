# ---------------------------------------
# Stage 1: Build & Dependencies
# ---------------------------------------
FROM python:3.14-slim AS builder

# 複製 uv 執行檔
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# 設定工作目錄
WORKDIR /app

# 先複製依賴定義檔，利用 Docker 快取機制
COPY pyproject.toml uv.lock ./

# 安裝依賴 (不建立虛擬環境，直接裝在系統，因為容器本身已是隔離環境)
RUN uv pip install --system --no-cache -r pyproject.toml

# ---------------------------------------
# Stage 2: Production Run
# ---------------------------------------
FROM python:3.14-slim

WORKDIR /app

# 設定環境變數
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# 從 builder 階段複製已安裝的 Python 套件
COPY --from=builder /usr/local/lib/python3.14/site-packages /usr/local/lib/python3.14/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# 複製應用程式原始碼
COPY ./app ./app
COPY ./alembic.ini ./alembic.ini

# 暴露 FastAPI 預設 Port
EXPOSE 8000

# 啟動命令 (生產環境建議移除 --reload)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--forwarded-allow-ips", "*"]