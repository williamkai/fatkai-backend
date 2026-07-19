#!/bin/bash
set -euo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-/backup}"
UPLOAD_DIR="${UPLOAD_DIR:-/uploads}"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
DB_FILENAME="fatkai_db_${TIMESTAMP}.sql.gz"
UPLOADS_FILENAME="fatkai_uploads_${TIMESTAMP}.tar"
CHECKSUM_FILENAME="fatkai_backup_${TIMESTAMP}.sha256"
RETAIN_DAYS="${BACKUP_RETAIN_DAYS:-7}"
RCLONE_DEST="${BACKUP_RCLONE_DEST:-gdrive:FastAPI_Backups}"

DB_PATH="${BACKUP_DIR}/${DB_FILENAME}"
UPLOADS_PATH="${BACKUP_DIR}/${UPLOADS_FILENAME}"
CHECKSUM_PATH="${BACKUP_DIR}/${CHECKSUM_FILENAME}"
LAST_SUCCESS_PATH="${BACKUP_DIR}/last_success"
STAGE_DIR=""

cleanup_stage() {
  if [[ -n "${STAGE_DIR}" && -d "${STAGE_DIR}" ]]; then
    rm -rf -- "${STAGE_DIR}"
  fi
}

trap cleanup_stage EXIT

if [[ ! -d "${BACKUP_DIR}" || ! -w "${BACKUP_DIR}" ]]; then
  echo "❌ 備份目錄不存在或無法寫入：${BACKUP_DIR}" >&2
  exit 1
fi

if [[ ! -d "${UPLOAD_DIR}" || ! -r "${UPLOAD_DIR}" || ! -x "${UPLOAD_DIR}" ]]; then
  echo "❌ 圖片目錄不存在或無法讀取：${UPLOAD_DIR}" >&2
  exit 1
fi

if [[ ! "${RETAIN_DAYS}" =~ ^[0-9]+$ ]]; then
  echo "❌ BACKUP_RETAIN_DAYS 必須是非負整數" >&2
  exit 1
fi

: "${DATABASE__POSTGRES__PASSWORD:?缺少資料庫密碼}"
: "${DATABASE__POSTGRES__USER:?缺少資料庫使用者}"
: "${DATABASE__POSTGRES__DB_NAME:?缺少資料庫名稱}"

exec 9> "${BACKUP_DIR}/.backup.lock"
if ! flock -n 9; then
  echo "❌ 已有另一個備份程序執行中" >&2
  exit 1
fi

STAGE_DIR=$(mktemp -d "${BACKUP_DIR}/.backup_${TIMESTAMP}.XXXXXX")
DB_STAGE_PATH="${STAGE_DIR}/${DB_FILENAME}"
UPLOADS_STAGE_PATH="${STAGE_DIR}/${UPLOADS_FILENAME}"
CHECKSUM_STAGE_PATH="${STAGE_DIR}/${CHECKSUM_FILENAME}"

echo "=== 備份開始：$(date) ==="

# 1. 備份資料庫並壓縮
echo "📦 備份資料庫..."
PGPASSWORD="${DATABASE__POSTGRES__PASSWORD}" \
  pg_dump \
    -h db \
    -U "${DATABASE__POSTGRES__USER}" \
    -d "${DATABASE__POSTGRES__DB_NAME}" \
  | gzip > "${DB_STAGE_PATH}"
gzip -t "${DB_STAGE_PATH}"

echo "✅ 資料庫備份完成：${DB_FILENAME}"

# 2. 完整封存圖片；圖片格式通常已壓縮，因此只打包、不重複 gzip
echo "🖼️  封存圖片..."
tar -C "${UPLOAD_DIR}" -cf "${UPLOADS_STAGE_PATH}" .
tar -tf "${UPLOADS_STAGE_PATH}" > /dev/null
echo "✅ 圖片備份完成：${UPLOADS_FILENAME}"

# 3. 產生同批備份的完整性檢查檔
(
  cd "${STAGE_DIR}"
  sha256sum "${DB_FILENAME}" "${UPLOADS_FILENAME}" > "${CHECKSUM_FILENAME}"
  sha256sum -c "${CHECKSUM_FILENAME}"
)

# 4. checksum 最後發布，沒有 checksum 的本地批次一律視為不完整
mv "${DB_STAGE_PATH}" "${DB_PATH}"
mv "${UPLOADS_STAGE_PATH}" "${UPLOADS_PATH}"
mv "${CHECKSUM_STAGE_PATH}" "${CHECKSUM_PATH}"

# 5. checksum 最後上傳，作為遠端同批備份完成的標記
echo "☁️  上傳到 Google Drive..."
rclone copy "${DB_PATH}" "${RCLONE_DEST}" --verbose
rclone copy "${UPLOADS_PATH}" "${RCLONE_DEST}" --verbose
rclone copy "${CHECKSUM_PATH}" "${RCLONE_DEST}" --verbose

echo "✅ 上傳完成"

# 6. 記錄最後一次成功上傳，供部署後人工檢查
{
  echo "timestamp=${TIMESTAMP}"
  echo "database=${DB_FILENAME}"
  echo "uploads=${UPLOADS_FILENAME}"
  echo "checksum=${CHECKSUM_FILENAME}"
} > "${STAGE_DIR}/last_success"
mv "${STAGE_DIR}/last_success" "${LAST_SUCCESS_PATH}"

# 7. 僅清理本地舊備份；Google Drive 由管理者定期清理
echo "🧹 清理已達 ${RETAIN_DAYS} × 24 小時的本機備份..."
find "${BACKUP_DIR}" -maxdepth 1 -type f \
  \( \
    -name "fatkai_db_*.sql.gz" -o \
    -name "fatkai_uploads_*.tar" -o \
    -name "fatkai_backup_*.sha256" \
  \) \
  ! -newermt "${RETAIN_DAYS} days ago" -delete

echo "=== 備份結束：$(date) ==="
