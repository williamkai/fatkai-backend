# app/core/rate_limit.py
"""
Sliding Window 限流核心實作。

演算法：
  以當前時間往回推 `seconds` 秒作為時間窗口，
  用 Redis Sorted Set 記錄每次請求的時間戳（score）。
  窗口外的舊記錄會被清除，窗口內的請求數超過 `times` 則拒絕。

Fail-closed：Redis 異常時直接拒絕請求（安全優先）。

Key 格式：rate_limit:{path}:{ip}
  - 同一個 IP 對同一個 endpoint 各自獨立計算
"""

import time

from fastapi import Request
from loguru import logger
from redis.asyncio import Redis

from app.core.exceptions.types import RateLimitError
from app.core.setup.request_ip import get_client_ip


async def check_rate_limit(
    request: Request,
    redis: Redis,
    *,
    times: int,
    seconds: int,
) -> None:
    """
    Sliding window rate limit 檢查。

    Args:
        request: FastAPI Request
        redis: Redis client
        times: 時間窗口內允許的最大請求次數
        seconds: 時間窗口大小（秒）

    Raises:
        RateLimitError: 超過限制時拋出
    """
    ip = get_client_ip(request)
    path = request.scope["path"]
    key = f"rate_limit:{path}:{ip}"

    now = time.time()
    window_start = now - seconds

    try:
        pipe = redis.pipeline(transaction=True)
        # 清除窗口外的舊記錄
        pipe.zremrangebyscore(key, "-inf", window_start)
        # 加入本次請求（score = 時間戳，member = 時間戳字串確保唯一）
        pipe.zadd(key, {str(now): now})
        # 取得窗口內請求總數
        pipe.zcard(key)
        # 設定 key 過期時間，避免殘留
        pipe.expire(key, seconds + 1)
        results = await pipe.execute()
    except Exception as e:
        # Fail-closed：Redis 異常時拒絕請求
        logger.error(f"[RATE_LIMIT] Redis error for key={key}: {e}")
        raise RateLimitError() from e

    count: int = results[2]
    if count > times:
        logger.warning(f"[RATE_LIMIT] Exceeded: ip={ip} path={path} count={count}/{times}")
        raise RateLimitError()
