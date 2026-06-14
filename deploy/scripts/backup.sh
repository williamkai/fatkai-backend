#!/bin/bash
set -euo pipefail

BACKUP_DIR="/backup"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
FILENAME="fatkai_db_${TIMESTAMP}.sql.gz"
RETAIN_DAYS="${BACKUP_RETAIN_DAYS:-7}"
RCLONE_REMOTE="gdrive"
RCLONE_DEST="${RCLONE_REMOTE}:FastAPI_Backups"

echo "=== 備份開始：$(date) ==="

# 1. 備份資料庫並壓縮
echo "📦 備份資料庫..."
PGPASSWORD="${DATABASE__POSTGRES__PASSWORD}" \
  pg_dump \
    -h db \
    -U "${DATABASE__POSTGRES__USER}" \
    -d "${DATABASE__POSTGRES__DB_NAME}" \
  | gzip > "${BACKUP_DIR}/${FILENAME}"

echo "✅ 備份完成：${FILENAME}（$(du -sh "${BACKUP_DIR}/${FILENAME}" | cut -f1)）"

# 2. 上傳到 Google Drive
echo "☁️  上傳到 Google Drive..."
rclone copy \
  "${BACKUP_DIR}/${FILENAME}" \
  "${RCLONE_DEST}" \
  --drive-service-account-file=/secrets/gdrive-key.json \
  --verbose

echo "✅ 上傳完成"

# 3. 清理本地舊備份
echo "🧹 清理 ${RETAIN_DAYS} 天前的備份..."
find "${BACKUP_DIR}" -name "fatkai_db_*.sql.gz" -mtime "+${RETAIN_DAYS}" -delete

echo "=== 備份結束：$(date) ==="
