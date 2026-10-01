"""RedisConfig.url 密碼編碼回歸測試（N4）。"""

import pytest
from redis.asyncio.connection import parse_url

from app.core.config import RedisConfig


@pytest.mark.unit
@pytest.mark.parametrize("password", ["plain", "p@ss:w/rd#1%2", "含 空白&?="])
def test_redis_url_given_reserved_characters_in_password_will_round_trip(password: str) -> None:
    """密碼含 / @ : # % 等 URL 保留字元時，URL 仍能被正確解析回原密碼與 host。"""
    config = RedisConfig(host="redis", port=6379, password=password, db=2)

    parsed = parse_url(config.url)

    assert parsed.get("password") == password
    assert parsed.get("host") == "redis"
    assert parsed.get("port") == 6379
    assert parsed.get("db") == 2


@pytest.mark.unit
def test_redis_url_given_no_password_will_omit_auth() -> None:
    assert RedisConfig(host="redis", port=6379).url == "redis://redis:6379/0"
