.PHONY: dk-db-up dk-db-down dk-db-logs dk-db-clean mg-gen mg-up mg-down dev lint clean

# ==============================================================================
# 變數設定
# ==============================================================================
COMPOSE_DB := docker compose -f deploy/docker/docker-compose.db.yml --env-file .env
UV_RUN := uv run

# ==============================================================================
# Docker 基礎設施操作
# ==============================================================================
dk-db-up:
	$(COMPOSE_DB) up -d

dk-db-down:
	$(COMPOSE_DB) down

dk-db-logs:
	$(COMPOSE_DB) logs -f

dk-db-clean:
	$(COMPOSE_DB) down -v

# ==============================================================================
# Alembic 遷移檔操作
# ==============================================================================
mg-gen:
	@if [ -z "$(m)" ]; then echo "❌ 請提供遷移訊息，例如: make mg-gen m=\"message\""; exit 1; fi
	$(UV_RUN) alembic -c deploy/alembic.ini revision --autogenerate -m "$(m)"

mg-up:
	$(UV_RUN) alembic -c deploy/alembic.ini upgrade head

mg-down:
	$(UV_RUN) alembic -c deploy/alembic.ini downgrade -1

# ==============================================================================
# 開發體驗優化 (DX)
# ==============================================================================
dev:
	$(UV_RUN) uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

lint:
	$(UV_RUN) ruff check . --fix
	$(UV_RUN) ruff format .

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -exec rm -rf {} +
	find . -type d -name ".ruff_cache" -exec rm -rf {} +