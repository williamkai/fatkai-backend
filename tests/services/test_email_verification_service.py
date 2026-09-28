# tests/services/test_email_verification_service.py
"""EmailVerificationService 單元測試（註冊暫存／重發；Redis 以記憶體模擬）。"""

from __future__ import annotations

import json
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.asyncio import Redis
from redis.exceptions import WatchError

from app.core.exceptions import ConflictError
from app.features.auth.services.email_verification_service import EmailVerificationService
from app.features.auth.services.pending_registration_store import PendingRegistrationStore
from app.features.user.repositories import UserRepository
from app.features.user.schemas.user_schema import UserCreate
from app.shared.security import verify_password


class _InMemoryRedis:
    """模擬 decode_responses=True 的 Redis：字串 key／value、pipeline set／delete／execute。"""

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


def _user_create() -> UserCreate:
    return UserCreate(
        username="newuser",
        email="new@example.com",
        password="Password123",
        turnstile_token="0.x",
    )


def _svc(*, user_repo: AsyncMock, redis: _InMemoryRedis, email_sender: AsyncMock) -> EmailVerificationService:
    return EmailVerificationService(
        user_repo=user_repo,
        pending_store=PendingRegistrationStore(cast(Redis, redis)),
        email_sender=email_sender,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_email_already_registered_will_raise_conflict() -> None:
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=object())
    email_sender = AsyncMock()
    svc = _svc(user_repo=user_repo, redis=_InMemoryRedis(), email_sender=email_sender)

    with pytest.raises(ConflictError, match="此 Email 已經被註冊"):
        await svc.register_user_with_email_verification(_user_create())

    email_sender.send_verification_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_username_taken_will_raise_conflict() -> None:
    user_repo = AsyncMock(spec=UserRepository)

    # 模擬 get_registration_conflicts 回傳結果：email 不存在，但 username 已存在
    conflicts_mock = MagicMock()
    conflicts_mock.email_exists = False
    conflicts_mock.username_exists = True
    user_repo.get_registration_conflicts = AsyncMock(return_value=conflicts_mock)

    email_sender = AsyncMock()
    svc = _svc(user_repo=user_repo, redis=_InMemoryRedis(), email_sender=email_sender)

    with pytest.raises(ConflictError, match="此使用者名稱已經被使用"):
        await svc.register_user_with_email_verification(_user_create())

    email_sender.send_verification_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_username_pending_in_redis_will_raise_conflict() -> None:
    user_repo = AsyncMock(spec=UserRepository)

    # 模擬 DB 檢查：Email 與 Username 皆未被註冊
    conflicts_mock = MagicMock()
    conflicts_mock.email_exists = False
    conflicts_mock.username_exists = False
    user_repo.get_registration_conflicts = AsyncMock(return_value=conflicts_mock)

    redis = _InMemoryRedis()
    redis._data["pending_reg_username:newuser"] = "some_other_token"
    email_sender = AsyncMock()
    svc = _svc(user_repo=user_repo, redis=redis, email_sender=email_sender)

    with pytest.raises(ConflictError, match="此使用者名稱已在等待驗證中"):
        await svc.register_user_with_email_verification(_user_create())

    email_sender.send_verification_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_ok_will_store_redis_and_send_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.features.auth.services.pending_registration_store.secrets.token_urlsafe",
        lambda _n: "tok_fixed",
    )
    monkeypatch.setattr(
        "app.features.auth.services.pending_registration_store.settings.FRONTEND_URL",
        "http://app.example/",
    )

    user_repo = AsyncMock(spec=UserRepository)

    # 模擬 DB 檢查：Email 與 Username 皆未被註冊
    conflicts_mock = MagicMock()
    conflicts_mock.email_exists = False
    conflicts_mock.username_exists = False
    user_repo.get_registration_conflicts = AsyncMock(return_value=conflicts_mock)

    redis = _InMemoryRedis()
    email_sender = AsyncMock()
    svc = _svc(user_repo=user_repo, redis=redis, email_sender=email_sender)

    result = await svc.register_user_with_email_verification(_user_create())

    assert result == {"message": "驗證信已寄出，請至信箱完成驗證以建立帳號"}
    assert redis._data.get("pending_reg_email:new@example.com") == "tok_fixed"
    assert redis._data.get("pending_reg_username:newuser") == "tok_fixed"
    raw = redis._data.get("pending_reg:tok_fixed")
    assert raw is not None
    stored = json.loads(raw)
    assert stored["email"] == "new@example.com"
    assert stored["username"] == "newuser"
    assert verify_password("Password123", stored["password_hash"]) is True

    email_sender.send_verification_email.assert_awaited_once_with(
        to_email="new@example.com",
        verify_link="http://app.example/verify?token=tok_fixed",
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_no_pending_email_will_return_generic_success_without_sending() -> None:
    """反枚舉：查無 pending 資料時仍回 200 通用訊息，不寄信也不洩漏帳號狀態。"""
    email_sender = AsyncMock()
    svc = _svc(
        user_repo=AsyncMock(spec=UserRepository),
        redis=_InMemoryRedis(),
        email_sender=email_sender,
    )

    result = await svc.resend_verification("missing@example.com")

    assert result == {"message": "若該信箱有待驗證的註冊資料，系統已寄出驗證信"}
    email_sender.send_verification_email.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_email_key_without_token_data_will_cleanup_without_sending() -> None:
    redis = _InMemoryRedis()
    redis._data["pending_reg_email:ghost@example.com"] = "gone_token"
    email_sender = AsyncMock()
    svc = _svc(
        user_repo=AsyncMock(spec=UserRepository),
        redis=redis,
        email_sender=email_sender,
    )

    result = await svc.resend_verification("ghost@example.com")

    assert result == {"message": "若該信箱有待驗證的註冊資料，系統已寄出驗證信"}
    assert "pending_reg_email:ghost@example.com" not in redis._data
    email_sender.send_verification_email.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_pending_and_missing_email_will_return_identical_response_shape() -> None:
    """反枚舉：有無 pending 註冊資料，回應外觀必須完全相同，只有內部是否寄信不同。"""
    redis_with_pending = _InMemoryRedis()
    redis_with_pending._data["pending_reg_email:has-pending@example.com"] = "tok"
    redis_with_pending._data["pending_reg_username:haspending"] = "tok"
    redis_with_pending._data["pending_reg:tok"] = json.dumps(
        {"email": "has-pending@example.com", "username": "haspending", "password_hash": "hx"},
    )
    email_sender_with_pending = AsyncMock()
    svc_with_pending = _svc(
        user_repo=AsyncMock(spec=UserRepository),
        redis=redis_with_pending,
        email_sender=email_sender_with_pending,
    )
    svc_without_pending = _svc(
        user_repo=AsyncMock(spec=UserRepository),
        redis=_InMemoryRedis(),
        email_sender=AsyncMock(),
    )

    result_with_pending = await svc_with_pending.resend_verification("has-pending@example.com")
    result_without_pending = await svc_without_pending.resend_verification("missing@example.com")

    assert result_with_pending == result_without_pending
    email_sender_with_pending.send_verification_email.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_ok_will_rotate_token_and_send_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.features.auth.services.pending_registration_store.secrets.token_urlsafe",
        lambda _n: "new_tok",
    )
    monkeypatch.setattr(
        "app.features.auth.services.pending_registration_store.settings.FRONTEND_URL",
        "https://fe.example/",
    )

    redis = _InMemoryRedis()
    redis._data["pending_reg_email:re@example.com"] = "old_tok"
    redis._data["pending_reg_username:reuser"] = "old_tok"
    redis._data["pending_reg:old_tok"] = json.dumps(
        {"email": "re@example.com", "username": "reuser", "password_hash": "hx"},
    )

    email_sender = AsyncMock()
    svc = _svc(
        user_repo=AsyncMock(spec=UserRepository),
        redis=redis,
        email_sender=email_sender,
    )

    result = await svc.resend_verification("re@example.com")

    assert result == {"message": "若該信箱有待驗證的註冊資料，系統已寄出驗證信"}
    assert "pending_reg:old_tok" not in redis._data
    assert redis._data.get("pending_reg_email:re@example.com") == "new_tok"
    assert json.loads(redis._data["pending_reg:new_tok"])["username"] == "reuser"

    email_sender.send_verification_email.assert_awaited_once_with(
        to_email="re@example.com",
        verify_link="https://fe.example/verify?token=new_tok",
    )
