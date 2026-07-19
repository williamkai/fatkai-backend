import asyncio
from contextlib import suppress
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.core.exceptions import DatabaseError
from app.database.redis import RedisManager


async def _read_command(reader: asyncio.StreamReader) -> list[bytes] | None:
    array_header = await reader.readline()
    if not array_header:
        return None
    item_count = int(array_header[1:])
    command: list[bytes] = []
    for _ in range(item_count):
        bulk_header = await reader.readline()
        item_length = int(bulk_header[1:])
        command.append((await reader.readexactly(item_length + 2))[:-2])
    return command


async def _serve_redis(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    responding: asyncio.Event,
    writers: set[asyncio.StreamWriter],
) -> None:
    writers.add(writer)
    try:
        while command := await _read_command(reader):
            await responding.wait()
            response = b"+PONG\r\n" if command[0].upper() == b"PING" else b"+OK\r\n"
            writer.write(response)
            await writer.drain()
    except ConnectionError, asyncio.IncompleteReadError:
        pass
    finally:
        writers.discard(writer)
        writer.close()
        with suppress(ConnectionError):
            await writer.wait_closed()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_init_given_default_config_will_set_finite_socket_deadlines() -> None:
    manager = RedisManager()
    manager.init()
    client = manager.get_client()
    try:
        kwargs = client.connection_pool.connection_kwargs
        assert kwargs["socket_connect_timeout"] == settings.DATABASE.redis.socket_connect_timeout_seconds
        assert kwargs["socket_timeout"] == settings.DATABASE.redis.socket_timeout_seconds
        assert kwargs["health_check_interval"] == settings.DATABASE.redis.health_check_interval_seconds
        assert kwargs["socket_keepalive"] is True
        assert kwargs["retry_on_timeout"] is False
    finally:
        await client.aclose()
        await manager.close()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_check_connection_given_stalled_server_will_timeout_then_reconnect() -> None:
    responding = asyncio.Event()
    writers: set[asyncio.StreamWriter] = set()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await _serve_redis(reader, writer, responding, writers)

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    assert server.sockets
    port = int(server.sockets[0].getsockname()[1])
    redis_config = settings.DATABASE.redis.model_copy(
        update={
            "host": "127.0.0.1",
            "port": port,
            "password": None,
            "db": 0,
            "socket_connect_timeout_seconds": 0.05,
            "socket_timeout_seconds": 0.05,
            "health_check_interval_seconds": 0,
        }
    )
    manager = RedisManager()
    try:
        with patch.object(settings.DATABASE, "redis", redis_config):
            manager.init()
            async with asyncio.timeout(0.5):
                with pytest.raises(DatabaseError, match="Redis 連線失敗"):
                    await manager.check_connection()
            responding.set()
            async with asyncio.timeout(0.5):
                await manager.check_connection()
    finally:
        responding.set()
        await manager.close()
        server.close()
        await server.wait_closed()
        for writer in tuple(writers):
            writer.close()
            with suppress(ConnectionError):
                await writer.wait_closed()
