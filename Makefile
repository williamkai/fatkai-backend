.PHONY: help dev db-up db-down db-logs db-clean mig-status mig-hist mig-gen mig-up mig-down sync add add-dev lint lint-fix format quality test test-cov clean reset-env

# ===== 0. 全域變數設定 =====
# 使用 .env 作為預設環境變數檔案
ENV_FILE := .env
# 測試環境專用變數
TEST_ENV_FILE := .env.test
# 統一使用 uv 執行指令
UV_RUN := uv run
# Docker Compose 指令封裝 (讀取 .env 並指定資料庫專用的 yaml)
COMPOSE_DB := docker compose -f deploy/docker/docker-compose.db.yml --env-file $(ENV_FILE)

# 預設指令：顯示幫助選單
help:
	@echo "Fatkai API - 高效率開發指令集"
	@echo "==================================================================="
	@echo "🚀 [開發]          make dev            (啟動 FastAPI 測試伺服器)"
	@echo "-------------------------------------------------------------------"
	@echo "🐳 [Docker]        make db-up          (啟動資料庫/Redis 容器)"
	@echo "                   make db-down        (停止並移除容器)"
	@echo "                   make db-logs        (查看容器日誌)"
	@echo "                   make db-clean       (停止並⚠️刪除所有資料庫 Volume)"
	@echo "-------------------------------------------------------------------"
	@echo "🗄️  [資料庫遷移]    make mig-status     (查看目前遷移版本)"
	@echo "                   make mig-hist       (查看遷移歷史紀錄)"
	@echo "                   make mig-up         (執行遷移升級至最新版)"
	@echo "                   make mig-down       (降級回到上一個版本)"
	@echo "                   make mig-gen m=\"x\"  (自動產生遷移腳本)"
	@echo "-------------------------------------------------------------------"
	@echo "📦 [套件管理]      make sync           (同步環境套件)"
	@echo "                   make add pkg=xxx    (安裝正式套件)"
	@echo "                   make add-dev pkg=x  (安裝開發環境專用套件)"
	@echo "-------------------------------------------------------------------"
	@echo "🔎 [代碼品質]      make lint           (檢查程式碼語法錯誤)"
	@echo "                   make quality        (一鍵執行修復、格式化與 Lint)"
	@echo "-------------------------------------------------------------------"
	@echo "🧪 [測試]          make test           (執行所有測試)"
	@echo "                   make test-int       (執行 integration 整合測試)"
	@echo "                   make test-srv       (執行 services 單元測試)"
	@echo "                   make test-util      (執行 utility 工具測試)"
	@echo "                   make test-only f=X  (執行指定檔案，例如 f=tests/services/test_user_service.py)"
	@echo "                   make test-cov       (執行所有測試並產出覆蓋率報告)"
	@echo "-------------------------------------------------------------------"
	@echo "🧹 [清理]          make clean          (清理快取與暫存檔)"
	@echo "                   make reset-env      (🧨 刪除虛擬環境與 Lock 檔)"
	@echo "==================================================================="

# ===== 1. 本地開發 =====
dev:
	$(UV_RUN) uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# ===== 2. Docker 基礎設施管理 =====
db-up:
	@echo "🐳 正在啟動基礎設施容器..."
	$(COMPOSE_DB) up -d

db-down:
	@echo "🛑 正在停止容器..."
	$(COMPOSE_DB) down

db-logs:
	$(COMPOSE_DB) logs -f

db-clean:
	@echo "⚠️  警告：正在刪除所有資料庫持久化數據..."
	$(COMPOSE_DB) down -v

# ===== 3. 資料庫遷移 (Alembic) =====
mig-status:
	$(UV_RUN) alembic -c deploy/alembic.ini current

mig-hist:
	$(UV_RUN) alembic -c deploy/alembic.ini history

mig-gen:
	@if [ -z "$(m)" ]; then \
		echo "❌ 請提供遷移訊息，例如: make mig-gen m=\"add_new_table\""; \
		exit 1; \
	fi
	@# 生成 migration，隱藏標準訊息但保留錯誤
	@$(UV_RUN) alembic -c deploy/alembic.ini revision --autogenerate -m "$(m)" 1>/dev/null || true
	@# 先執行 Ruff 自動修復，隱藏詳細輸出
	@$(UV_RUN) ruff check . --fix 1>/dev/null || true
	@$(UV_RUN) ruff format . 1>/dev/null || true
	@echo "✅ Migration 生成完成。"

mig-up:
	$(UV_RUN) alembic -c deploy/alembic.ini upgrade head

mig-down:
	$(UV_RUN) alembic -c deploy/alembic.ini downgrade -1

# ===== 4. 套件管理 (uv) =====
sync:
	uv sync

add:
	@if [ -z "$(pkg)" ]; then echo "❌ 請提供套件名稱，例如: make add pkg=httpx"; exit 1; fi
	uv add $(pkg)

add-dev:
	@if [ -z "$(pkg)" ]; then echo "❌ 請提供套件名稱，例如: make add-dev pkg=pytest"; exit 1; fi
	uv add --dev $(pkg)

# ===== 5. 程式碼品質 (Ruff) =====
lint:
	$(UV_RUN) ruff check .

quality:
	$(UV_RUN) ruff check . --fix
	$(UV_RUN) ruff format .
	@echo "✨ 代碼品質優化完成。"

# ===== 6. 自動化測試 (Pytest) =====
test:
	@echo "🧪 正在載入 $(TEST_ENV_FILE) 並執行所有測試..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest -v'

test-int:
	@echo "🧪 正在執行整合測試 (integration)..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest -v tests/integration'

test-srv:
	@echo "🧪 正在執行服務層單元測試 (services)..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest -v tests/services'

test-util:
	@echo "🧪 正在執行工具層測試 (utility)..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest -v tests/utility'

test-only:
	@if [ -z "$(f)" ]; then echo "❌ 請提供檔案路徑，例如: make test-only f=tests/services/test_auth_service.py"; exit 1; fi
	@echo "🧪 正在執行指定測試: $(f)"
	@$(UV_RUN) bash -c "set -a; source $(TEST_ENV_FILE); set +a; pytest -v $(f)"

test-cov:
	@echo "📊 正在執行所有測試並計算覆蓋率..."
	@$(UV_RUN) bash -c 'set -a; source $(TEST_ENV_FILE); set +a; pytest --cov=app --cov-report=term-missing'
# ===== 7. 清理與維護 =====
clean:
	@echo "🧹 正在清理暫存檔案..."
	@find . -type d -name "__pycache__" -exec rm -rf {} +
	@find . -type d -name ".pytest_cache" -exec rm -rf {} +
	@find . -type d -name ".ruff_cache" -exec rm -rf {} +
	@rm -rf htmlcov .coverage
	@echo "✅ 清理完成。"

reset-env: clean
	@echo "🧨 正在重置開發環境..."
	@rm -rf .venv uv.lock
	@echo "⚠️  環境已重置。請執行 'make sync' 重新建立環境。"
