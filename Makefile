.PHONY: help run run-workers db-up db-down db-clean mig-gen mig-up mig-down mig-status lint format typecheck test test-services test-only test-cov clean

# ===== 0. 全域變數設定 =====
ENV_FILE := .env
TEST_ENV_FILE := .env.test
UV_RUN := uv run
COMPOSE_DB := docker compose -f deploy/docker/docker-compose.db.yml --env-file $(ENV_FILE)

# 預設指令：顯示幫助選單
help:
	@echo "Fatkai API - 高效率開發指令集"
	@echo "==================================================================="
	@echo "🚀 [開發]           make run            (啟動 FastAPI 測試伺服器)"
	@echo "                   .env 設 DEBUG_SQL=true 可印 SQL 內容與每請求查詢次數"
	@echo "                   make run-workers    (啟動 4 個 Workers 進行併發測試)"
	@echo "-------------------------------------------------------------------"
	@echo "🐳 [Docker]        make db-up          (啟動資料庫/Redis 容器)"
	@echo "                   make db-down        (停止並移除容器)"
	@echo "                   make db-clean       (停止並⚠️刪除所有資料庫 Volume)"
	@echo "-------------------------------------------------------------------"
	@echo "🗄️  [資料庫遷移]     make mig-gen m=\"x\"  (自動產生遷移腳本並格式化)"
	@echo "                   make mig-up         (執行遷移升級至最新版)"
	@echo "                   make mig-down       (降級回到上一個版本)"
	@echo "                   make mig-status     (查看遷移狀態)"
	@echo "-------------------------------------------------------------------"
	@echo "🔎 [代碼品質]       make lint           (執行 Ruff 檢查與修復)"
	@echo "                   make format         (執行 Ruff 格式化)"
	@echo "                   make typecheck      (執行 Pyright 型別檢查)"
	@echo "-------------------------------------------------------------------"
	@echo "🧪 [測試]           make test           (執行所有測試)"
	@echo "                   make test-services  (僅 Service 層單元測試 tests/services)"
	@echo "                   make test-only f=X  (執行指定測試檔案)"
	@echo "                   make test-cov       (執行測試並產出覆蓋率報告)"
	@echo "-------------------------------------------------------------------"
	@echo "🧹 [清理]          make clean          (清理快取、暫存檔與虛擬環境)"
	@echo "==================================================================="

# ===== 1. 本地開發 =====
run:
	$(UV_RUN) uvicorn app.main:app --reload \
		--reload-dir app \
		--reload-exclude '.venv' \
		--reload-exclude '.git' \
		--host 0.0.0.0 --port 8000

run-workers:
	@echo "🚀 啟動 4 個 Workers 進行併發測試..."
	$(UV_RUN) uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4

# ===== 2. Docker 基礎設施管理 =====
db-up:
	@echo "🐳 正在啟動基礎設施容器..."
	$(COMPOSE_DB) up -d

db-down:
	@echo "🛑 正在停止容器..."
	$(COMPOSE_DB) down

db-clean:
	@echo "⚠️  警告：正在刪除所有資料庫持久化數據..."
	$(COMPOSE_DB) down -v

# ===== 3. 資料庫遷移 (Alembic) =====
mig-gen:
	@if [ -z "$(m)" ]; then \
		echo "❌ 請提供遷移訊息，例如: make mig-gen m=\"add_new_table\""; \
		exit 1; \
	fi
	@$(UV_RUN) alembic -c deploy/alembic.ini revision --autogenerate -m "$(m)"
	@$(UV_RUN) ruff check . --fix 1>/dev/null || true
	@$(UV_RUN) ruff format . 1>/dev/null || true
	@echo "✅ Migration 生成完成。"

mig-up:
	$(UV_RUN) alembic -c deploy/alembic.ini upgrade head

mig-down:
	$(UV_RUN) alembic -c deploy/alembic.ini downgrade -1

mig-status:
	@$(UV_RUN) alembic -c deploy/alembic.ini current
	@echo "------------------------------------------------"
	@echo "最後產生的遷移檔位於："
	@ls -t deploy/migrations/versions/*.py | head -1
# ===== 4. 程式碼品質 (Ruff) =====
lint:
	$(UV_RUN) ruff check . --fix
	@echo "✨ Lint 檢查與修復完成。"

format:
	$(UV_RUN) ruff format .
	@echo "✨ 格式化完成。"

typecheck:
	@echo "🔎 正在執行 Pyright 型別檢查 (app)..."
	@$(UV_RUN) pyright app
	@echo "✅ 型別檢查通過。"

# ===== 5. 自動化測試 (Pytest) =====
test:
	@echo "🧪 正在載入 $(TEST_ENV_FILE) 並執行所有測試..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest -v'

test-services:
	@echo "🧪 正在載入 $(TEST_ENV_FILE) 並執行 tests/services 單元測試..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest -v tests/services'

test-only:
	@if [ -z "$(f)" ]; then echo "❌ 請提供檔案路徑，例如: make test-only f=tests/services/test_auth_service.py"; exit 1; fi
	@echo "🧪 正在執行指定測試: $(f)"
	@$(UV_RUN) bash -c "set -a; source $(TEST_ENV_FILE); set +a; pytest -v $(f)"

test-cov:
	@echo "📊 正在執行所有測試並計算覆蓋率..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest --cov=app --cov-report=term-missing'

# ===== 6. 清理與維護 =====
clean:
	@echo "🧹 正在清理暫存檔案與環境..."
	@find . -type d -name "__pycache__" -exec rm -rf {} +
	@find . -type d -name ".pytest_cache" -exec rm -rf {} +
	@find . -type d -name ".ruff_cache" -exec rm -rf {} +
	@rm -rf htmlcov .coverage .venv uv.lock
	@echo "✅ 清理完成。若需重建環境請執行 'uv sync'。"
