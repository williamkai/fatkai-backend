# tests/workers/test_image_toon_config.py
"""image_toon worker 設定的單元測試：Redis 連線字串組裝。"""

from urllib.parse import unquote, urlsplit

import pytest

from workers.image_toon.config import WorkerSettings


@pytest.mark.unit
@pytest.mark.parametrize("password", ["plain", "p@ss:word/with#chars", "100%/@:?"])
def test_redis_connection_url_given_reserved_characters_in_password_will_round_trip(password: str) -> None:
    settings = WorkerSettings(redis_url="redis://redis:6379/2", redis_username="image_toon", redis_password=password)

    parts = urlsplit(settings.redis_connection_url)

    assert parts.hostname == "redis"
    assert parts.port == 6379
    assert parts.path == "/2"
    assert parts.username == "image_toon"
    assert parts.password is not None
    assert unquote(parts.password) == password


@pytest.mark.unit
def test_redis_connection_url_given_no_password_will_return_redis_url_unchanged() -> None:
    settings = WorkerSettings(redis_url="redis://localhost:6379/0", redis_password=None)

    assert settings.redis_connection_url == "redis://localhost:6379/0"
