"""
Sliding Window 限流核心實作。

演算法：
  以當前時間往回推 `seconds` 秒作為時間窗口，
  用 Redis Sorted Set 記錄每次請求的時間戳（score）。
  窗口外的舊記錄會被清除，窗口內的請求數超過 `times` 則拒絕。

Fail-closed：Redis 異常時直接拒絕請求（安全優先）。

Key 格式：rate_limit:{scope}:{ip}
  - scope預設為request path；高成本route可指定共同logical bucket
"""

import time
from uuid import uuid4

from loguru import logger
from redis.asyncio import Redis
from starlette.requests import HTTPConnection

from app.core.exceptions.types import RateLimitError
from app.core.setup.request_ip import get_client_ip


async def check_rate_limit(
    connection: HTTPConnection,
    redis: Redis,
    *,
    times: int,
    seconds: int,
    bucket: str | None = None,
) -> None:
    """
    Sliding window rate limit 檢查。

    Args:
        connection: FastAPI Request 或 WebSocket（共同基底 HTTPConnection）
        redis: Redis client
        times: 時間窗口內允許的最大請求次數
        seconds: 時間窗口大小（秒）
        bucket: 多個route共用的logical bucket；省略時使用request path

    Raises:
        RateLimitError: 超過限制時拋出
    """
    ip = get_client_ip(connection)
    scope_name = bucket or connection.scope["path"]
    key = f"rate_limit:{scope_name}:{ip}"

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
