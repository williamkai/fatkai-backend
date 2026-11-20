"""
Sliding Window 限流核心實作。

演算法：
  以當前時間往回推 `seconds` 秒作為時間窗口，
  用 Redis Sorted Set 記錄每次請求的時間戳（score）。
  窗口外的舊記錄會被清除，窗口內的請求數超過 `times` 則拒絕。

Fail-closed：Redis 異常時直接拒絕請求（安全優先）。

Key 格式：rate_limit:{scope}:{ip}
  - 指定 identity（例如 user:{id}）時以它取代 ip，額度不隨 IP 改變
  - scope預設為request path；高成本route可指定共同logical bucket
"""

import time
from uuid import uuid4

from loguru import logger
from redis.asyncio import Redis
from starlette.requests import HTTPConnection

from app.core.exceptions.types import RateLimitError
from app.core.request_ip import get_client_ip


async def check_rate_limit(  # noqa: PLR0913
    connection: HTTPConnection,
    redis: Redis,
    *,
    times: int,
    seconds: int,
    bucket: str | None = None,
    identity: str | None = None,
) -> None:
    """Sliding window rate limit 檢查。

    connection 可為 Request 或 WebSocket；bucket 供多個 route 共用，省略時用 request path。
    identity 省略時以 client IP 為限流身分。
    超過 times／seconds 的限制，或 Redis 異常（fail-closed）時拋出 RateLimitError。
    """
    scope_name = bucket or connection.scope["path"]
    key = f"rate_limit:{scope_name}:{identity or get_client_ip(connection)}"

    now = time.time()
    window_start = now - seconds

    try:
        pipe = redis.pipeline(transaction=True)
        # 清除窗口外的舊記錄
        pipe.zremrangebyscore(key, "-inf", window_start)
        # 加入本次請求（score = 時間戳；member 額外附 uuid4，避免同一 clock tick 的請求互相覆寫彼此的計數）
        pipe.zadd(key, {f"{now}:{uuid4()}": now})
        # 取得窗口內請求總數
        pipe.zcard(key)
        # 設定 key 過期時間，避免殘留
        pipe.expire(key, seconds + 1)
        results = await pipe.execute()
    except Exception as error:
        # Fail-closed：Redis 異常時拒絕請求
        logger.bind(
            scope=scope_name,
            exception_type=type(error).__name__,
        ).error("[RATE_LIMIT] Redis operation failed")
        raise RateLimitError() from error

    count: int = results[2]
    if count > times:
        logger.bind(scope=scope_name, count=count, limit=times).warning("[RATE_LIMIT] Request budget exceeded")
        raise RateLimitError()
