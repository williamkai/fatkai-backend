.PHONY: help bench-food-recommendation shop-simulate-payment run run-workers worker-image-toon tune-image-toon dk-up dk-down dk-clean db-mig db-up db-down db-status diagrams-er diagrams-deps openapi-export weight-trend-golden family-build family-crawl family-clean lint format typecheck typecheck-workers test test-services test-integration test-api test-note-pilot test-only test-cov show-cov clean

# ===== 0. 全域變數設定 =====
ENV_FILE := .env
TEST_ENV_FILE := .env.test
UV_RUN := uv run
COMPOSE_DB := docker compose -f deploy/docker/docker-compose.db.yml --env-file $(ENV_FILE)
TEST_ENV_SETUP := set -euo pipefail; test -f $(TEST_ENV_FILE); set -a; source $(TEST_ENV_FILE); set +a
# 預設指令：顯示幫助選單
help:
	@echo "Fatkai API - 高效率開發指令集"
	@echo "==================================================================="
	@echo "🚀 [開發]           make run            (啟動 FastAPI 測試伺服器)"
	@echo "                   .env 設 DEBUG_SQL=true 可印 SQL 內容與每請求查詢次數"
	@echo "                   make run-workers    (啟動 4 個 Workers 進行併發測試)"
	@echo "                   make worker-image-toon (啟動圖片轉換 worker，連本機 Redis 與 uploads)"
	@echo "                   make tune-image-toon ARGS=\"...\" (圖片轉換調參數工具)"
	@echo "                   make shop-simulate-payment trade_no=X [result=paid|failed] [amount=N] (模擬本機付款通知)"
	@echo "-------------------------------------------------------------------"
	@echo "🐳 [Docker]        make dk-up          (啟動資料庫/Redis 容器)"
	@echo "                   make dk-down        (停止並移除容器)"
	@echo "                   make dk-clean       (停止並⚠️刪除所有資料庫 Volume)"
	@echo "-------------------------------------------------------------------"
	@echo "🗄️  [資料庫遷移]     make db-mig m=\"x\"  (自動產生遷移腳本並格式化)"
	@echo "                   make db-up         (執行遷移升級至最新版)"
	@echo "                   make db-down       (降級回到上一個版本，會刪除新版本的資料表)"
	@echo "                   make db-status     (查看遷移狀態)"
	@echo "-------------------------------------------------------------------"
	@echo "📐 [文件圖表]       make diagrams-er    (由 Model 產生 Mermaid ER 圖到 docs/diagrams/er/)"
	@echo "                   make diagrams-deps  (分析 import 產生依賴圖並檢查分層規則)"
	@echo "                   make openapi-export out=PATH (離線匯出 OpenAPI 規格，供前端產生型別)"
	@echo "                   make bench-food-recommendation [args=\"--foods 400 --repeats 20 --json\"] (食物推薦引擎手動基準，非測試)"
	@echo "                   make weight-trend-golden out=PATH (匯出體重趨勢黃金資料，供前端本機運算比對)"
	@echo "-------------------------------------------------------------------"
	@echo "🍙 [全家匯入]       詳見 scripts/family_mart/README.md"
	@echo "                   匯入檔已整理好放在 scripts/family_mart/import/（進版控），由 Postman 或前端頁面送出"
	@echo "                   make family-build   (改了 rules/ 規則才需要；重新轉換並更新 import/，報告在 out/reports/)"
	@echo "                   make family-crawl   (很少用：重爬全家網站，結果放 out/crawl/)"
	@echo "                   make family-clean   (清掉 out/)"
	@echo "-------------------------------------------------------------------"
	@echo "🔎 [代碼品質]       make lint           (執行 Ruff 檢查與修復)"
	@echo "                   make format         (執行 Ruff 格式化)"
	@echo "                   make typecheck      (檢查 app 與全部 tests)"
	@echo "-------------------------------------------------------------------"
	@echo "🧪 [測試]           make test           (執行所有測試)"
	@echo "                   make test-services  (僅 Service 層單元測試 tests/services)"
	@echo "                   make test-integration (執行全部 integration tests)"
	@echo "                   make test-api       (執行全部 API integration tests)"
	@echo "                   make test-note-pilot (執行新版 Note API 試點)"
	@echo "                   make test-only f=X  (僅單一檔案／node；目錄請用 portfolio target)"
	@echo "                   make test-cov       (執行測試並產出覆蓋率報告)"
	@echo "                   make show-cov       (顯示覆蓋率報告)"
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

shop-simulate-payment:
	@test -n "$(trade_no)" || (echo "❌ 請提供 trade_no=交易編號"; exit 2)
	$(UV_RUN) python -m scripts.simulate_shop_payment "$(trade_no)" --result "$(or $(result),paid)" $(if $(amount),--amount "$(amount)")

run-workers:
	@echo "🚀 啟動 4 個 Workers 進行併發測試..."
	$(UV_RUN) uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 --ws-max-size 16384

# 圖片轉換 worker：由 $(ENV_FILE) 的 Redis 設定組出連線字串，與 make run 共用同一個 Redis 與 uploads 目錄
worker-image-toon:
	@echo "🎨 啟動圖片轉換 worker（Ctrl+C 結束）..."
	@$(UV_RUN) --group image-toon bash -c 'set -euo pipefail; set -a; source $(ENV_FILE); set +a; \
		auth=""; if [ -n "$${DATABASE__REDIS__PASSWORD:-}" ]; then auth=":$${DATABASE__REDIS__PASSWORD}@"; fi; \
		export IMAGE_TOON_REDIS_URL="redis://$${auth}$${DATABASE__REDIS__HOST}:$${DATABASE__REDIS__PORT}/$${DATABASE__REDIS__DB:-0}"; \
		export IMAGE_TOON_UPLOADS_DIR="$${UPLOAD_DIR:-uploads}"; \
		export IMAGE_TOON_MODELS_DIR="$${IMAGE_TOON_MODELS_DIR:-models}"; \
		export IMAGE_TOON_TORCH_THREADS="$${IMAGE_TOON_TORCH_THREADS:-$$(nproc)}"; \
		exec python -m workers.image_toon.main'

# 圖片轉換調參數工具；參數以 ARGS 傳入，例如：
#   make tune-image-toon ARGS="--presets models/presets_lab.toml --style cartoon --image food.jpg --sweep strength=0.5,0.6,0.7"
tune-image-toon:
	@$(UV_RUN) --group image-toon python -m workers.image_toon.tune $(ARGS)

# ===== 2. Docker 基礎設施管理 =====
dk-up:
	@echo "🐳 正在啟動基礎設施容器..."
	$(COMPOSE_DB) up -d

dk-down:
	@echo "🛑 正在停止容器..."
	$(COMPOSE_DB) down

dk-clean:
	@echo "⚠️  警告：正在刪除所有資料庫持久化數據..."
	$(COMPOSE_DB) down -v

# ===== 3. 資料庫遷移 (Alembic) =====
db-mig:
	@if [ -z "$(m)" ]; then \
		echo "❌ 請提供遷移訊息，例如: make db-mig m=\"add_new_table\""; \
		exit 1; \
	fi
	@$(UV_RUN) alembic -c deploy/alembic.ini revision --autogenerate -m "$(m)"
	@$(UV_RUN) ruff check . --fix 1>/dev/null || true
	@$(UV_RUN) ruff format . 1>/dev/null || true
	@echo "✅ Migration 生成完成。"

db-up:
	$(UV_RUN) alembic -c deploy/alembic.ini upgrade head

db-down:
	$(UV_RUN) alembic -c deploy/alembic.ini downgrade -1

db-status:
	@$(UV_RUN) alembic -c deploy/alembic.ini current
	@echo "------------------------------------------------"
	@echo "最後產生的遷移檔位於："
	@ls deploy/migrations/versions/*.py | sort | tail -1

# ===== 3.5 文件圖表 =====
diagrams-er:
	$(UV_RUN) python -m scripts.gen_er_diagrams

diagrams-deps:
	$(UV_RUN) python -m scripts.gen_dependency_diagrams

openapi-export:
	$(UV_RUN) python -m scripts.export_openapi $(out)

bench-food-recommendation:
	$(UV_RUN) python -m scripts.bench_food_recommendation $(args)

weight-trend-golden:
	$(UV_RUN) python -m scripts.export_weight_trend_golden $(out)

# ===== 3.6 全家匯入（說明與流程見 scripts/family_mart/README.md）=====
FAMILY_OUT := scripts/family_mart/out

# 只讀 source/ 與 rules/，寫 import/（要進版控的匯入檔）與 out/reports/（報告）；不連資料庫
family-build:
	$(UV_RUN) python -m scripts.family_mart.build

# 重爬全家網站（很少用）：結果在 out/crawl/，確認後自行覆蓋 source/ 的兩個檔
family-crawl:
	$(UV_RUN) python -m scripts.family_mart.crawl --output $(FAMILY_OUT)/crawl/cmnos.json --list-only --filter 1 --filter 2 --filter 3 --filter 4 --filter 5
	$(UV_RUN) python -m scripts.family_mart.crawl --ids-file $(FAMILY_OUT)/crawl/cmnos.json --output $(FAMILY_OUT)/crawl/foods-details.json --interval 1

family-clean:
	rm -rf $(FAMILY_OUT)

# ===== 4. 程式碼品質 (Ruff) =====
lint:
	$(UV_RUN) ruff check . --fix
	@echo "✨ Lint 檢查與修復完成。"

format:
	$(UV_RUN) ruff format .
	@echo "✨ 格式化完成。"

typecheck:
	@echo "🔎 正在執行 Pyright 型別檢查 (app + 全部 tests)..."
	@$(UV_RUN) pyright app tests
	@echo "✅ 型別檢查通過。"

# workers/image_toon 需要 image-toon 依賴群組（torch／diffusers／Pillow）才能解析 import，
# 與 app／tests 的 typecheck 分開執行；第一次執行會安裝該依賴群組（含 CPU 版 torch，體積大）。
typecheck-workers:
	@echo "🔎 正在執行 Pyright 型別檢查 (workers，含 image-toon 依賴群組)..."
	@$(UV_RUN) --group image-toon pyright -p pyrightconfig.workers.json
	@echo "✅ Worker 型別檢查通過。"

# ===== 5. 自動化測試 (Pytest) =====
test:
	@echo "🧪 正在載入 $(TEST_ENV_FILE) 並執行所有測試..."
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); pytest -q'

test-services:
	@echo "🧪 正在載入 $(TEST_ENV_FILE) 並執行 tests/services 單元測試..."
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); pytest -q tests/services'

test-integration:
	@echo "🧪 正在執行全部 integration 測試..."
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); pytest -q tests/integration'

test-api:
	@echo "🧪 正在執行全部 API integration 測試..."
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); pytest -q tests/integration/api'

test-note-pilot:
	@echo "🧪 正在執行 transactional harness 與 Note API 試點..."
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); pytest -q tests/integration/test_transactional_harness.py tests/integration/api/test_note_api_integration.py tests/integration/api/test_note_public_api_integration.py'

test-only:
	@if [ -z "$(f)" ]; then echo "❌ 請提供單一測試檔案或 node id"; exit 1; fi
	@echo "🧪 正在執行指定測試: $(f)"
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); path="$${1%%::*}"; if [ ! -f "$$path" ]; then echo "❌ test-only 不接受目錄；請改用 make test-api 或 make test-integration"; exit 2; fi; pytest -q "$$1"' -- "$(f)"

test-cov:
	@echo "📊 正在執行所有測試並計算覆蓋率..."
	@$(UV_RUN) bash -c '$(TEST_ENV_SETUP); pytest --cov=app --cov-report=term-missing --cov-report=html'

# ===== 6. 覆蓋率報告 =====


show-cov:
	@if [ -f htmlcov/index.html ]; then \
		open htmlcov/index.html || xdg-open htmlcov/index.html; \
	else \
		echo "❌ 找不到覆蓋率報告，請先執行 make test-cov"; \
	fi

# ===== 7. 清理與維護 =====
clean:
	@echo "🧹 正在清理暫存檔案與環境..."
	@find . -type d -name "__pycache__" -exec rm -rf {} +
	@find . -type d -name ".pytest_cache" -exec rm -rf {} +
	@find . -type d -name ".ruff_cache" -exec rm -rf {} +
	@rm -rf htmlcov .coverage .venv
	@echo "✅ 清理完成。若需重建環境請執行 'uv sync'。"
