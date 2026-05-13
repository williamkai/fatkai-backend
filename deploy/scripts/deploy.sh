#!/bin/bash
set -euo pipefail

GHCR_PAT="${GHCR_PAT:?需要設定 GHCR_PAT}"
GITHUB_ACTOR="${GITHUB_ACTOR:?需要設定 GITHUB_ACTOR}"
PROJECT_DIR="/home/william/fatkai-api"
COMPOSE_FILE="deploy/docker/docker-compose-deploy.yml"

LOGFILE="${PROJECT_DIR}/logs/deploy.log"
mkdir -p "$(dirname "$LOGFILE")"

# === 新增：日誌輪替 (保留最近 5 次) ===
for i in {4..1}; do
    [ -f "${LOGFILE}.$i" ] && mv "${LOGFILE}.$i" "${LOGFILE}.$((i+1))"
done
[ -f "${LOGFILE}" ] && mv "${LOGFILE}" "${LOGFILE}.1"
# ==================================

handle_error() {
    echo "❌ 部署失敗，輸出最後日誌..."
    # 新增 --env-file .env
    docker compose --env-file .env -f "$COMPOSE_FILE" logs --tail=30 backend || true
    exit 1
}
trap 'handle_error' ERR

{
    echo "=== 部署開始：$(date) ==="
    cd "$PROJECT_DIR"

    echo "🐳 登入 GHCR..."
    echo "${GHCR_PAT}" | docker login ghcr.io -u "${GITHUB_ACTOR}" --password-stdin

    echo "⬇️ 拉取最新 API 映像..."
    docker compose --env-file .env -f "$COMPOSE_FILE" pull backend

    echo "🚀 重啟所有服務..."
    docker compose --env-file .env -f "$COMPOSE_FILE" up -d --remove-orphans

    echo "🔄 重啟 Nginx 以更新 DNS 解析..."
    docker compose --env-file .env -f "$COMPOSE_FILE" restart nginx

    echo "⏳ 等待資料庫就緒..."
    sleep 10

    echo "🛠️ 執行 Alembic 資料庫 Migration..."
    docker compose --env-file .env -f "$COMPOSE_FILE" exec -T backend \
        alembic -c deploy/alembic.ini upgrade head

    echo "🔄 Migration 完成，重啟 Backend 使 Bootstrap 生效..."
    docker compose --env-file .env -f "$COMPOSE_FILE" restart backend

    echo "⏳ 等待服務就緒..."
    sleep 15

    echo "🧹 清理過期映像..."
    docker image prune -f

    echo "✅ 部署成功：$(date)"

} > "$LOGFILE" 2>&1

echo "✅ 部署完成，詳見 $LOGFILE"
