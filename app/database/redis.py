from collections.abc import AsyncGenerator

from redis.asyncio import ConnectionPool, Redis

from app.core.config import settings
from app.core.exceptions import DatabaseError


class RedisManager:
    def __init__(self) -> None:
        self._pool: ConnectionPool | None = None

    def init(self) -> None:
        """建立 Redis 連線池"""
        self._pool = ConnectionPool.from_url(
            settings.DATABASE.redis.url,
            max_connections=20,
            decode_responses=True,
            socket_connect_timeout=settings.DATABASE.redis.socket_connect_timeout_seconds,
            socket_timeout=settings.DATABASE.redis.socket_timeout_seconds,
            socket_keepalive=True,
            retry_on_timeout=False,
            health_check_interval=settings.DATABASE.redis.health_check_interval_seconds,
        )

    async def close(self) -> None:
        """關閉 Redis 連線池"""
        if self._pool:
            await self._pool.aclose()
            self._pool = None

    def get_client(self) -> Redis:
        """取得 Redis client。這個 client 是通用的，WS 推播（RealtimeSubscriber／publish_event，
        見 app/core/realtime/）只是眾多用途之一，跟 rate limit、token 黑名單、OTP 等共用同一個
        連線池；WS 沒有專屬的 Redis 實例。"""
        if self._pool is None:
            raise DatabaseError(message="Redis 連線池尚未初始化")
        return Redis(connection_pool=self._pool)

    async def check_connection(self) -> None:
        """啟動時測試 Redis 連線"""
        try:
            async with self.get_client() as client:
                response = await client.execute_command("PING")
                if response is not True and response != "PONG":
                    raise DatabaseError(message="Redis 健康檢查失敗")
        except DatabaseError:
            raise
        except Exception as e:
            raise DatabaseError(message="Redis 連線失敗") from e


redis_manager = RedisManager()


async def get_redis() -> AsyncGenerator[Redis]:
    """依賴注入用，用完自動釋放連線"""
    async with redis_manager.get_client() as client:
        yield client
