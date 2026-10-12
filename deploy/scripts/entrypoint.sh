#!/bin/bash
set -euo pipefail

echo "🛠️ Running Alembic migrations..."
alembic -c deploy/alembic.ini upgrade head

echo "🚀 Starting Uvicorn..."
# --proxy-headers：backend 沒有對外公開的 port，只有 nginx 能連進來，信任其 X-Forwarded-* 是安全的；
# 沒有這個旗標，request.url.scheme 永遠是 http，Starlette 自動補結尾斜線的 307 redirect 會導去錯的 scheme
# --ws-max-size：留言 WS 為免登入端點、聊天 WS 單則訊息上限 1000 字，預設 16 MiB 的 frame 上限只會被濫用
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 --proxy-headers --forwarded-allow-ips='*' --ws-max-size 16384
