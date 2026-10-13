# tests/services/test_verify_email_use_case.py
"""CompleteRegistrationUseCase 單元測試（Redis 以記憶體模擬、Repository 以 mock）。"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError, WatchError

from app.core.exceptions import AuthenticationError, ConflictError, DatabaseError, RoleMissingError
from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.auth.services.user_provisioning_service import UserProvisioningService
from app.features.auth.use_cases.complete_registration_use_case import CompleteRegistrationUseCase
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
    UserSocialAccountRepository,
)
from app.shared.security import hash_password, verify_password

_PASSWORD = "Secret123"


class _InMemoryRedis:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def pipeline(self, transaction: bool = True) -> _RedisPipeline:
        return _RedisPipeline(self)

    async def get(self, key: str) -> str | None:
        return self._data.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self._data.pop(key, None) is not None else 0


class _RedisPipeline:
    def __init__(self, store: _InMemoryRedis) -> None:
        self._store = store
        self._ops: list[tuple[Any, ...]] = []
        self._watched_values: dict[str, str | None] = {}
        self._in_transaction = False

    async def __aenter__(self) -> _RedisPipeline:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: Any,
    ) -> None:
        self._reset()

    async def watch(self, *keys: str) -> None:
        if self._in_transaction:
            raise RuntimeError("Cannot issue WATCH after MULTI")

        for key in keys:
            self._watched_values.setdefault(key, self._store._data.get(key))

    async def unwatch(self) -> None:
        self._watched_values.clear()

    def multi(self) -> None:
        self._in_transaction = True

    async def get(self, key: str) -> str | None:
        return self._store._data.get(key)

    async def mget(self, *keys: str) -> list[str | None]:
        return [self._store._data.get(key) for key in keys]

    def set(
        self,
        key: str,
        value: str,
        ex: int | None = None,
    ) -> _RedisPipeline:
        self._ops.append(("set", key, value, ex))
        return self

    def delete(self, *keys: str) -> _RedisPipeline:
        for key in keys:
            self._ops.append(("delete", key))
        return self

    async def execute(self) -> list[Any]:
        try:
            self._raise_if_watched_keys_changed()

            results: list[Any] = []

            for op in self._ops:
                operation = op[0]

                if operation == "set":
                    _, key, value, _ex = op
                    self._store._data[key] = value
                    results.append(True)
                    continue

                if operation == "delete":
                    _, key = op
                    deleted = self._store._data.pop(key, None) is not None
                    results.append(int(deleted))
                    continue

                raise AssertionError(f"Unsupported Redis pipeline operation: {operation}")

            return results
        finally:
            self._reset()

    def _raise_if_watched_keys_changed(self) -> None:
        for key, watched_value in self._watched_values.items():
            if self._store._data.get(key) != watched_value:
                raise WatchError("Watched variable changed")

    def _reset(self) -> None:
        self._ops.clear()
        self._watched_values.clear()
        self._in_transaction = False


def _use_case(
    mock_db: AsyncMock,
    *,
    user_repo: AsyncMock,
    redis: _InMemoryRedis,
    role_repo: AsyncMock | None = None,
    system_module_repo: AsyncMock | None = None,
) -> CompleteRegistrationUseCase:
    resolved_modules = system_module_repo or AsyncMock(spec=SystemModuleRepository)
    if system_module_repo is None:
        resolved_modules.get_by_codes = AsyncMock(return_value=[])
    provisioning = UserProvisioningService(
        session=mock_db,
        user_repo=user_repo,
        role_repo=role_repo or AsyncMock(spec=UserRoleRepository),
        system_module_repo=resolved_modules,
        user_module_access_repo=AsyncMock(spec=UserModuleAccessRepository),
        social_repo=AsyncMock(spec=UserSocialAccountRepository),
    )
    return CompleteRegistrationUseCase(
        session=mock_db,
        user_repo=user_repo,
        user_provisioning=provisioning,
        pending_store=PendingRegistrationStore(cast(Redis, redis)),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_invalid_token_will_raise_authentication_error(mock_db: AsyncMock) -> None:
    use_case = _use_case(
        mock_db,
        user_repo=AsyncMock(spec=UserRepository),
        redis=_InMemoryRedis(),
    )

    with pytest.raises(AuthenticationError, match="驗證連結無效或已過期"):
        await use_case.execute("bad", _PASSWORD)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_no_default_role_will_raise_role_missing(mock_db: AsyncMock) -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg:t1"] = json.dumps(
        {"email": "e@example.com", "username": "u1", "password_hash": "h"},
    )
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=None)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    with pytest.raises(RoleMissingError, match="系統錯誤：找不到預設角色"):
        await use_case.execute("t1", _PASSWORD)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_create_returns_none_will_raise_database_error(mock_db: AsyncMock) -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg:t2"] = json.dumps(
        {"email": "e2@example.com", "username": "u2", "password_hash": "h2"},
    )
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.create = AsyncMock(return_value=None)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    with pytest.raises(DatabaseError, match="建立帳號失敗"):
        await use_case.execute("t2", _PASSWORD)


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    from sqlalchemy.exc import IntegrityError

    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_database_error_unique_violation_will_raise_conflict(
    mock_db: AsyncMock,
) -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg:t_db_race"] = json.dumps(
        {"email": "dbrace@example.com", "username": "dbraceuser", "password_hash": "h"},
    )
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)
    user_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    with pytest.raises(ConflictError, match="此使用者名稱或 Email 已被使用"):
        await use_case.execute("t_db_race", _PASSWORD)

    mock_db.rollback.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_database_error_and_email_exists_will_succeed_idempotently(
    mock_db: AsyncMock,
) -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg:t_idem"] = json.dumps(
        {"email": "idem@example.com", "username": "idemuser", "password_hash": "h"},
    )
    redis._data["pending_reg_email:idem@example.com"] = "t_idem"
    redis._data["pending_reg_username:idemuser"] = "t_idem"

    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(
        side_effect=[None, SimpleNamespace(id=1, password_hash=hash_password(_PASSWORD))]
    )
    user_repo.get_by_username = AsyncMock(return_value=None)
    user_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    result = await use_case.execute("t_idem", _PASSWORD)

    assert result == {"message": "註冊完成，請至登入頁面登入"}
    mock_db.rollback.assert_awaited_once()
    assert "pending_reg:t_idem" not in redis._data
    assert "pending_reg_email:idem@example.com" not in redis._data
    assert "pending_reg_username:idemuser" not in redis._data


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_database_error_and_username_taken_will_raise_conflict(
    mock_db: AsyncMock,
) -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg:t_user_race"] = json.dumps(
        {"email": "newrace@example.com", "username": "takenuser", "password_hash": "h"},
    )
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(side_effect=[None, SimpleNamespace(id=99)])
    user_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    with pytest.raises(ConflictError, match="此使用者名稱已被使用"):
        await use_case.execute("t_user_race", _PASSWORD)

    mock_db.rollback.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_ok_will_commit_and_clear_redis(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.features.auth.services.user_provisioning_service.UserProfile",
        SimpleNamespace,
    )
    mock_db.commit = AsyncMock()
    redis = _InMemoryRedis()
    redis._data["pending_reg:t3"] = json.dumps(
        {"email": "ok@example.com", "username": "okuser", "password_hash": "h3"},
    )
    redis._data["pending_reg_email:ok@example.com"] = "t3"
    redis._data["pending_reg_username:okuser"] = "t3"

    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=42))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.create = AsyncMock(return_value=SimpleNamespace(id=99))
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    result = await use_case.execute("t3", _PASSWORD)

    assert result == {"message": "註冊完成，請至登入頁面登入"}
    mock_db.commit.assert_awaited_once()
    user_repo.create.assert_awaited_once()
    create_kw = user_repo.create.await_args[0][0]
    assert create_kw["role_id"] == 42
    assert create_kw["is_active"] is True
    assert create_kw["email"] == "ok@example.com"
    # 密碼來自這次請求本人輸入的值；pending 內升級前遺留的 password_hash（"h3"）一律忽略
    assert create_kw["password_hash"] != "h3"
    assert verify_password(_PASSWORD, create_kw["password_hash"])
    assert "pending_reg:t3" not in redis._data
    assert "pending_reg_email:ok@example.com" not in redis._data
    assert "pending_reg_username:okuser" not in redis._data


def _seed_pending(redis: _InMemoryRedis, token: str, email: str, username: str) -> None:
    redis._data[f"pending_reg:{token}"] = json.dumps({"email": email, "username": username, "password_hash": "h"})
    redis._data[f"pending_reg_email:{email}"] = token
    redis._data[f"pending_reg_username:{username}"] = token


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_commit_failure_will_keep_pending_token_for_retry(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-003：建帳 commit 失敗時不清 Redis，同一 token 仍可重試。"""
    monkeypatch.setattr("app.features.auth.services.user_provisioning_service.UserProfile", SimpleNamespace)
    mock_db.commit = AsyncMock(side_effect=DatabaseError())
    redis = _InMemoryRedis()
    _seed_pending(redis, "t-commit", "commit@example.com", "commituser")
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=42))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.create = AsyncMock(return_value=SimpleNamespace(id=99))
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)

    with pytest.raises(DatabaseError):
        await use_case.execute("t-commit", _PASSWORD)

    assert "pending_reg:t-commit" in redis._data


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_redis_delete_fails_after_commit_will_be_idempotent_on_retry(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-003：commit 成功但清 Redis 失敗；同 token 重試時偵測 User 已存在，冪等清理並回成功、不再建帳。"""
    monkeypatch.setattr("app.features.auth.services.user_provisioning_service.UserProfile", SimpleNamespace)
    mock_db.commit = AsyncMock()
    redis = _InMemoryRedis()
    _seed_pending(redis, "t-del", "del@example.com", "deluser")
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=42))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.create = AsyncMock(return_value=SimpleNamespace(id=99))
    user_repo.get_by_email = AsyncMock(
        side_effect=[None, SimpleNamespace(id=99, password_hash=hash_password(_PASSWORD))]
    )
    user_repo.get_by_username = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis)
    real_delete = use_case.pending_store.delete
    use_case.pending_store.delete = AsyncMock(side_effect=[RedisError("down"), None])  # type: ignore[method-assign]

    with pytest.raises(RedisError):
        await use_case.execute("t-del", _PASSWORD)
    use_case.pending_store.delete = real_delete  # type: ignore[method-assign]
    result = await use_case.execute("t-del", _PASSWORD)

    assert result == {"message": "註冊完成，請至登入頁面登入"}
    user_repo.create.assert_awaited_once()
    mock_db.commit.assert_awaited_once()
    assert "pending_reg:t-del" not in redis._data


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "existing",
    [
        SimpleNamespace(id=7, password_hash=None),
        SimpleNamespace(id=7, password_hash=hash_password("Another123")),
    ],
    ids=["google-account-without-password", "different-password"],
)
async def test_execute_given_email_registered_with_other_credentials_will_raise_conflict_and_clear_pending(
    mock_db: AsyncMock, existing: SimpleNamespace
) -> None:
    """S3：期間已用 Google 註冊或密碼不同時，不可回報成功（這次輸入的密碼沒有被套用）；待驗證資料仍要清掉。"""
    redis = _InMemoryRedis()
    _seed_pending(redis, "t-taken", "taken@example.com", "takenuser")
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=existing)
    use_case = _use_case(mock_db, user_repo=user_repo, redis=redis)

    with pytest.raises(ConflictError, match="此 Email 已完成註冊"):
        await use_case.execute("t-taken", _PASSWORD)

    assert "pending_reg:t-taken" not in redis._data
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_username_taken_will_not_hash_password(
    mock_db: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """bcrypt 很貴：衝突檢查未通過前不可先雜湊密碼。"""
    hasher = AsyncMock(return_value="never-used")
    monkeypatch.setattr("app.features.auth.use_cases.complete_registration_use_case.hash_password_async", hasher)
    redis = _InMemoryRedis()
    _seed_pending(redis, "t-name", "name@example.com", "dupname")
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=SimpleNamespace(id=3))
    use_case = _use_case(mock_db, user_repo=user_repo, redis=redis)

    with pytest.raises(ConflictError, match="此使用者名稱已被使用"):
        await use_case.execute("t-name", _PASSWORD)

    hasher.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_malformed_pending_payload_will_raise_authentication_error(mock_db: AsyncMock) -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg:t-bad"] = json.dumps({"username": "nomail"})
    use_case = _use_case(mock_db, user_repo=AsyncMock(spec=UserRepository), redis=redis)

    with pytest.raises(AuthenticationError, match="驗證連結無效或已過期"):
        await use_case.execute("t-bad", _PASSWORD)
