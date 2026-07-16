from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from dataclasses import dataclass
from hashlib import blake2b
from typing import ClassVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import Settings
from app.core.exceptions import AppExceptionError


class IntegrationTestInfrastructureError(AppExceptionError):
    """整合測試基礎設施無法安全啟動。"""

    status_code = 500
    code = "TEST_INFRASTRUCTURE_ERROR"
    message = "整合測試基礎設施錯誤"


class UnsafeTestResourceError(IntegrationTestInfrastructureError):
    """測試資源不符合專用環境限制。"""


@dataclass(frozen=True, slots=True)
class TestResourceIdentity:
    """會遭到重設或清除的整合測試資源識別資訊。"""

    __test__: ClassVar[bool] = False

    mode: str
    postgres_host: str
    postgres_port: int
    postgres_database: str
    redis_host: str
    redis_port: int
    redis_database: int


_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_DEFAULT_REDIS_PORT = 6379


def validate_test_resource_identity(identity: TestResourceIdentity) -> None:
    """在任何破壞性清理前，驗證設定指向本機專用測試資源。"""
    mismatches = _unsafe_identity_fields(identity)
    if mismatches:
        details = ", ".join(mismatches)
        raise UnsafeTestResourceError(f"PostgreSQL 或 Redis 測試資源不安全：{details}")


def _unsafe_identity_fields(identity: TestResourceIdentity) -> list[str]:
    checks = (
        ("mode", identity.mode == "testing"),
        ("postgres_host", _is_loopback_host(identity.postgres_host)),
        ("postgres_port", _is_valid_port(identity.postgres_port)),
        ("postgres_database", _is_test_database(identity.postgres_database)),
        ("redis_host", _is_loopback_host(identity.redis_host)),
        (
            "redis_port",
            _is_valid_port(identity.redis_port) and identity.redis_port != _DEFAULT_REDIS_PORT,
        ),
        ("redis_database", identity.redis_database >= 0),
    )
    return [field_name for field_name, is_safe in checks if not is_safe]


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower().rstrip(".").strip("[]")
    return normalized in _LOOPBACK_HOSTS


def _is_valid_port(port: int) -> bool:
    return 1 <= port <= 65535


def _is_test_database(database: str) -> bool:
    normalized = database.strip().lower()
    return normalized.startswith("test") or "_test" in normalized or "-test" in normalized


def resource_identity_from_settings(settings: Settings) -> TestResourceIdentity:
    """由已載入的 Settings 建立不含秘密的資源識別資訊。"""
    return TestResourceIdentity(
        mode=settings.MODE,
        postgres_host=settings.DATABASE.postgres.host,
        postgres_port=settings.DATABASE.postgres.port,
        postgres_database=settings.DATABASE.postgres.db_name,
        redis_host=settings.DATABASE.redis.host,
        redis_port=settings.DATABASE.redis.port,
        redis_database=settings.DATABASE.redis.db,
    )


def validate_connected_database(*, configured_database: str, actual_database: str) -> None:
    """確認 PostgreSQL 實際連線目標與通過安全門的設定一致。"""
    if actual_database != configured_database:
        raise UnsafeTestResourceError(
            f"PostgreSQL 實際資料庫不安全：configured={configured_database}, actual={actual_database}"
        )


def validate_transactional_fixture_marker(
    *,
    node_id: str,
    fixture_names: Collection[str],
    has_transactional_marker: bool,
) -> None:
    """禁止未標記案例啟動會重建 schema 的 transactional fixture graph。"""
    if "transactional_app" in fixture_names and not has_transactional_marker:
        raise IntegrationTestInfrastructureError(
            f"{node_id} 使用 transactional fixtures，但缺少 @pytest.mark.transactional"
        )


def build_advisory_lock_key(database: str) -> int:
    """建立跨 Python process 穩定的 PostgreSQL advisory lock key。"""
    digest = blake2b(f"fatkai-integration:{database}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


async def fetch_current_database(connection: AsyncConnection) -> str:
    """讀取 PostgreSQL 回報的實際 database 名稱。"""
    try:
        value = await connection.scalar(select(func.current_database()))
    except Exception as e:
        raise IntegrationTestInfrastructureError("無法讀取 PostgreSQL current_database()") from e
    if not isinstance(value, str) or not value:
        raise IntegrationTestInfrastructureError("PostgreSQL 未回傳有效的 current_database()")
    return value


@asynccontextmanager
async def hold_advisory_lock(connection: AsyncConnection, *, lock_key: int) -> AsyncIterator[None]:
    """以同一條 connection 持有整個 integration session 的非阻塞鎖。"""
    await _acquire_advisory_lock(connection, lock_key=lock_key)
    body_error: BaseException | None = None
    try:
        yield
    except BaseException as e:
        body_error = e
        raise
    finally:
        try:
            await _release_advisory_lock(connection, lock_key=lock_key)
        except IntegrationTestInfrastructureError as cleanup_error:
            if body_error is None:
                raise
            failures = BaseExceptionGroup("測試 body 與 advisory unlock 均失敗", [body_error, cleanup_error])
            raise IntegrationTestInfrastructureError("測試執行失敗，且無法釋放 integration 測試資料庫鎖") from failures


async def _acquire_advisory_lock(connection: AsyncConnection, *, lock_key: int) -> None:
    try:
        acquired = await connection.scalar(select(func.pg_try_advisory_lock(lock_key)))
    except Exception as e:
        raise IntegrationTestInfrastructureError("無法取得 integration 測試資料庫鎖") from e
    if acquired is not True:
        raise IntegrationTestInfrastructureError("另一個 integration 測試程序正在使用共用測試資料庫")


async def _release_advisory_lock(connection: AsyncConnection, *, lock_key: int) -> None:
    try:
        released = await connection.scalar(select(func.pg_advisory_unlock(lock_key)))
    except Exception as e:
        raise IntegrationTestInfrastructureError("執行 integration 測試資料庫解鎖失敗") from e
    if released is not True:
        raise IntegrationTestInfrastructureError("無法釋放 integration 測試資料庫鎖")
