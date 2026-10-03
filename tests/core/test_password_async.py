import asyncio
import threading
import time

import pytest

from app.core.exceptions import AuthenticationError, PasswordTooLongError
from app.shared import security
from app.shared.security import hash_password_async, verify_password_async


@pytest.mark.unit
async def test_hash_and_verify_async_given_valid_password_will_roundtrip() -> None:
    password_hash = await hash_password_async("Password123")

    assert await verify_password_async("Password123", password_hash) is True
    assert await verify_password_async("Wrong12345", password_hash) is False


@pytest.mark.unit
async def test_hash_password_async_given_too_long_password_will_raise_same_error_as_sync() -> None:
    with pytest.raises(PasswordTooLongError):
        await hash_password_async("x" * 100)


@pytest.mark.unit
async def test_verify_password_async_given_invalid_hash_will_raise_authentication_error() -> None:
    with pytest.raises(AuthenticationError):
        await verify_password_async("Password123", "$2b$12$invalid")


@pytest.mark.unit
async def test_hash_password_async_given_burst_will_limit_concurrent_hashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = threading.Lock()
    state = {"running": 0, "peak": 0}

    def _slow_hash(_password: str) -> str:
        with lock:
            state["running"] += 1
            state["peak"] = max(state["peak"], state["running"])
        time.sleep(0.05)
        with lock:
            state["running"] -= 1
        return "hashed"

    monkeypatch.setattr(security, "hash_password", _slow_hash)
    monkeypatch.setattr(security, "_bcrypt_semaphore", asyncio.Semaphore(security._BCRYPT_MAX_CONCURRENCY))

    await asyncio.gather(*(hash_password_async("pw") for _ in range(12)))

    assert state["peak"] <= security._BCRYPT_MAX_CONCURRENCY


@pytest.mark.unit
async def test_hash_password_async_given_running_hash_will_not_block_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security, "hash_password", lambda _password: time.sleep(0.2) or "hashed")
    monkeypatch.setattr(security, "_bcrypt_semaphore", asyncio.Semaphore(security._BCRYPT_MAX_CONCURRENCY))
    ticks = 0

    async def _ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(_ticker())
    await hash_password_async("pw")
    ticker.cancel()

    assert ticks >= 5
