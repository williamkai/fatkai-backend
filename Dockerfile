# --- 第一階段：Builder (負責安裝套件) ---
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS builder

WORKDIR /app

# 1. 複製設定檔 (利用 Docker 快取機制，只要這兩檔沒變，這步就不重跑)
COPY pyproject.toml uv.lock ./

# 2. 安裝套件 (排除開發用的 ruff, pytest，並建立虛擬環境 .venv)
RUN uv sync --frozen --no-dev --no-install-project

# --- 第二階段：Runtime (真正的執行環境) ---
# 使用 slim 版 Python，確保映像檔只有 150MB 左右 or 3.14.0-slim
FROM python:3.14-slim

WORKDIR /app

# 3. 從 Builder 搬運已經安裝好的虛擬環境 (.venv)
COPY --from=builder /app/.venv /app/.venv

# 4. 複製你的程式碼資料夾
COPY app ./app
COPY deploy ./deploy
# 5. 設定路徑，讓系統直接使用 .venv 裡的執行檔
ENV PATH="/app/.venv/bin:$PATH"
# 防止 Python 產生快取檔，進一步減小空間
ENV PYTHONDONTWRITEBYTECODE=1

# 6. 啟動 (對應你的專案目錄 app/main.py)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
