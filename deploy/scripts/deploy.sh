#!/bin/bash
set -euo pipefail

GHCR_PAT="${GHCR_PAT:?需要設定 GHCR_PAT}"
GITHUB_ACTOR="${GITHUB_ACTOR:?需要設定 GITHUB_ACTOR}"
PROJECT_DIR="/home/william/fatkai-api"
COMPOSE_FILE="deploy/docker/docker-compose-deploy.yml"

LOGFILE="${PROJECT_DIR}/logs/deploy.log"
mkdir -p "$(dirname "$LOGFILE")"

for i in {4..1}; do
    [ -f "${LOGFILE}.$i" ] && mv "${LOGFILE}.$i" "${LOGFILE}.$((i+1))"
done
[ -f "${LOGFILE}" ] && mv "${LOGFILE}" "${LOGFILE}.1"

handle_error() {
    echo "❌ 部署失敗，輸出最後日誌..."
    docker compose --env-file .env -f "$COMPOSE_FILE" logs --tail=50 backend || true
    exit 1
}
trap 'handle_error' ERR

WORKER_WARNING=""

BACKUP_CONTAINER="fatkai_api_backup"
# compose 內的 PostgreSQL 資料 volume 邏輯名稱（實際名稱帶 project 前綴，改以 compose 標籤查詢）
PG_DATA_VOLUME_LABEL="com.docker.compose.volume=fatkai_api_pg_data"
PG_IMAGE="postgres:18-alpine"

# 回傳 0 代表 PostgreSQL 資料 volume 已有內容或無法確認（保守視為有資料）；1 代表確定沒有資料
pg_volume_has_data() {
    local volumes volume
    volumes="$(docker volume ls -q --filter "label=${PG_DATA_VOLUME_LABEL}")" || return 0
    [ -z "$volumes" ] && return 1
    while IFS= read -r volume; do
        local content
        # 以資料庫映像（伺服器上已存在）掛載唯讀檢查；無法執行時保守視為有資料
        content="$(docker run --rm --entrypoint ls -v "${volume}:/pgdata:ro" "$PG_IMAGE" -A /pgdata)" || return 0
        [ -n "$content" ] && return 0
    done <<<"$volumes"
    return 1
}

# 部署前備份：新版 backend 啟動時 entrypoint 會自動 alembic upgrade，必須先有可還原的備份點。
# - 備份容器「不存在」：先確認 PostgreSQL 資料 volume 沒有資料才視為首次部署並跳過；有資料（備份容器被誤刪）則中止
# - 備份容器存在但未執行，或備份失敗（含與排程備份同時執行而取不到 flock）：中止部署，不啟動新版 backend
# 以 backupuser 執行（與 cron 相同身分），避免 root 建立的 .backup.lock／備份檔讓之後排程備份無權限覆寫。
backup_before_deploy() {
    if ! docker inspect "$BACKUP_CONTAINER" >/dev/null 2>&1; then
        if pg_volume_has_data; then
            echo "❌ 找不到備份容器 ${BACKUP_CONTAINER}，但 PostgreSQL 資料 volume 已有資料（或無法確認）；不視為首次部署，中止部署（尚未啟動新版服務）。請先還原備份容器（docker compose up -d backup）並確認備份，再重新發版"
            return 1
        fi
        echo "ℹ️ 找不到備份容器 ${BACKUP_CONTAINER}，視為首次部署，略過部署前備份"
        return 0
    fi

    if [ "$(docker inspect -f '{{.State.Running}}' "$BACKUP_CONTAINER")" != "true" ]; then
        echo "❌ 備份容器 ${BACKUP_CONTAINER} 存在但未執行，無法備份；中止部署（尚未啟動新版服務）"
        return 1
    fi

    echo "💾 部署前備份（${BACKUP_CONTAINER}）..."
    if ! docker exec -u backupuser "$BACKUP_CONTAINER" /app/backup.sh; then
        echo "❌ 部署前備份失敗（若訊息為已有另一個備份程序執行中，代表排程備份進行中，請稍後重新發版）；中止部署（尚未啟動新版服務）"
        return 1
    fi
    echo "✅ 部署前備份完成"
}

# worker 屬於非核心服務：失敗只記錄警告，不中止部署、不影響 API（job 會留在 Redis Stream 等 worker 恢復後處理）。
# 放在 if 條件內的指令失敗不會觸發 set -e 與 ERR trap。
deploy_workers() {
    # 先取完整輸出再比對：若直接 pipe 給 grep -q，grep 提早結束會讓 compose 收到 SIGPIPE，在 pipefail 下誤判為未啟用
    if ! grep -qx image_toon <<<"$(docker compose --env-file .env -f "$COMPOSE_FILE" config --services)"; then
        echo "ℹ️ 未啟用 workers profile（COMPOSE_PROFILES=workers），略過 worker"
        return 0
    fi

    echo "⬇️ 拉取並重啟 image_toon worker..."
    if docker compose --env-file .env -f "$COMPOSE_FILE" pull image_toon &&
        docker compose --env-file .env -f "$COMPOSE_FILE" up -d --wait --wait-timeout 120 image_toon; then
        echo "✅ image_toon worker 已更新"
    else
        WORKER_WARNING="image_toon worker 部署失敗，API 不受影響；詳見 $LOGFILE"
        echo "⚠️ ${WORKER_WARNING}"
        docker compose --env-file .env -f "$COMPOSE_FILE" logs --tail=50 image_toon || true
    fi
}

{
    echo "=== 部署開始：$(date) ==="
    cd "$PROJECT_DIR"

    echo "🐳 登入 GHCR..."
    echo "${GHCR_PAT}" | docker login ghcr.io -u "${GITHUB_ACTOR}" --password-stdin

    echo "⬇️ 拉取最新 API 映像..."
    docker compose --env-file .env -f "$COMPOSE_FILE" pull backend

    backup_before_deploy || exit 1

    # COMPOSE_PROFILES 覆寫為空：只啟動與等待核心服務，worker 另外處理；
    # 已在執行的 worker 不會被 --remove-orphans 視為孤兒移除
    echo "🚀 建置備份映像並重啟核心服務..."
    COMPOSE_PROFILES= docker compose --env-file .env -f "$COMPOSE_FILE" up -d --build --wait --wait-timeout 180 --remove-orphans

    echo "🔄 重啟 Nginx 以更新 DNS 解析..."
    docker compose --env-file .env -f "$COMPOSE_FILE" restart nginx

    deploy_workers

    echo "🧹 清理過期映像..."
    docker image prune -f

    echo "✅ 部署成功：$(date)"

# 同時寫入伺服器 log 檔並輸出到 stdout（經 SSH 回傳到 GitHub Actions log），不必登入伺服器也能查看部署過程；
# 使用 process substitution 而非 pipe，區塊仍在目前 shell 執行，WORKER_WARNING 與 ERR trap 行為不變
} > >(tee "$LOGFILE") 2>&1

echo "✅ 部署完成，詳見 $LOGFILE"
if [ -n "$WORKER_WARNING" ]; then
    echo "⚠️ ${WORKER_WARNING}"
fi
