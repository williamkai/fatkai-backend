# tests/services/test_email_verification_service.py
"""EmailVerificationService 單元測試（Redis 以記憶體模擬、Repository／寄信以 mock）。"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.core.exceptions import AuthenticationError, BusinessError, ConflictError, DatabaseError, NotFoundError
from app.features.auth.services.email_verification_service import EmailVerificationService
from app.features.user.repositories import (
    SystemModuleRepository,
    UserModuleAccessRepository,
    UserRepository,
    UserRoleRepository,
)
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
    """支援 register／verify／resend 使用的兩段 set 或兩段 delete 後 execute。"""

    def __init__(self, store: _InMemoryRedis) -> None:
        self._store = store
        self._ops: list[tuple[Any, ...]] = []

    async def __aenter__(self) -> _RedisPipeline:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: Any,
    ) -> None:
        return None

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._ops.append(("set", key, value))

    async def delete(self, *keys: str) -> None:
        for k in keys:
            self._ops.append(("del", k))

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        for op in self._ops:
            if op[0] == "set":
                _, key, value = op
                self._store._data[key] = value
                results.append(True)
            else:
                _, key = op
                n = 1 if self._store._data.pop(key, None) is not None else 0
                results.append(n)
        self._ops.clear()
        return results


def _user_create() -> UserCreate:
    """建立通過驗證的註冊請求（Turnstile 欄位必填）。"""
    return UserCreate(
        username="newuser",
        email="new@example.com",
        password="Password123",
        turnstile_token="0.x",
    )


def _svc(
    mock_db: AsyncMock,
    *,
    user_repo: AsyncMock,
    role_repo: AsyncMock,
    redis: _InMemoryRedis,
    email_sender: AsyncMock,
    system_module_repo: AsyncMock | None = None,
    user_module_access_repo: AsyncMock | None = None,
) -> EmailVerificationService:
    return EmailVerificationService(
        mock_db,
        user_repo,
        role_repo,
        system_module_repo or AsyncMock(spec=SystemModuleRepository),
        user_module_access_repo or AsyncMock(spec=UserModuleAccessRepository),
        cast(Redis, redis),
        email_sender,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_email_already_registered_will_raise_conflict(mock_db: AsyncMock) -> None:
    """register_user_with_email_verification：email 已在 user 表時拋 ConflictError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=object())
    redis = _InMemoryRedis()
    email_sender = AsyncMock()
    role_repo = AsyncMock(spec=UserRoleRepository)
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=email_sender)

    body = _user_create()
    with pytest.raises(ConflictError, match="此 Email 已經被註冊"):
        await svc.register_user_with_email_verification(body)

    email_sender.send_verification_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_username_taken_will_raise_conflict(mock_db: AsyncMock) -> None:
    """register_user_with_email_verification：使用者名稱已被使用時拋 ConflictError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=object())
    redis = _InMemoryRedis()
    email_sender = AsyncMock()
    role_repo = AsyncMock(spec=UserRoleRepository)
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=email_sender)

    body = _user_create()
    with pytest.raises(ConflictError, match="此使用者名稱已經被使用"):
        await svc.register_user_with_email_verification(body)

    email_sender.send_verification_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_username_pending_in_redis_will_raise_conflict(mock_db: AsyncMock) -> None:
    """register_user_with_email_verification：相同 username 已有待驗證紀錄（不同 email）時拋 ConflictError。"""
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)  # DB 尚無此 username
    redis = _InMemoryRedis()
    redis._data["pending_reg_username:newuser"] = "some_other_token"  # 其他 email 已占用此 username
    email_sender = AsyncMock()
    role_repo = AsyncMock(spec=UserRoleRepository)
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=email_sender)

    body = _user_create()
    with pytest.raises(ConflictError, match="此使用者名稱已在等待驗證中"):
        await svc.register_user_with_email_verification(body)

    email_sender.send_verification_email.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_register_user_given_ok_will_store_redis_and_send_email(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """register_user_with_email_verification：寫入 Redis 雙 key、寄驗證信並回傳提示訊息。"""
    monkeypatch.setattr(
        "app.features.auth.services.email_verification_service.secrets.token_urlsafe",
        lambda _n: "tok_fixed",
    )
    monkeypatch.setattr(
        "app.features.auth.services.email_verification_service.settings.FRONTEND_URL", "http://app.example/"
    )

    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)
    redis = _InMemoryRedis()
    email_sender = AsyncMock()
    role_repo = AsyncMock(spec=UserRoleRepository)
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=email_sender)

    body = _user_create()
    result = await svc.register_user_with_email_verification(body)

    assert result == {"message": "帳號已建立，請到信箱進行驗證"}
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
async def test_verify_email_given_invalid_token_will_raise_authentication_error(mock_db: AsyncMock) -> None:
    """verify_email：Redis 無對應 token 時拋 AuthenticationError（連結無效或過期）。"""
    redis = _InMemoryRedis()
    svc = _svc(
        mock_db,
        user_repo=AsyncMock(spec=UserRepository),
        role_repo=AsyncMock(spec=UserRoleRepository),
        redis=redis,
        email_sender=AsyncMock(),
    )

    with pytest.raises(AuthenticationError, match="驗證連結無效或已過期"):
        await svc.verify_email("bad")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_given_no_default_role_will_raise_not_found(mock_db: AsyncMock) -> None:
    """verify_email：系統無預設角色時拋 NotFoundError。"""
    redis = _InMemoryRedis()
    redis._data["pending_reg:t1"] = json.dumps(
        {"email": "e@example.com", "username": "u1", "password_hash": "h"},
    )
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=None)
    svc = _svc(
        mock_db,
        user_repo=AsyncMock(spec=UserRepository),
        role_repo=role_repo,
        redis=redis,
        email_sender=AsyncMock(),
    )

    with pytest.raises(NotFoundError, match="系統錯誤：找不到預設角色"):
        await svc.verify_email("t1")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_given_create_returns_none_will_raise_database_error(mock_db: AsyncMock) -> None:
    """verify_email：user_repo.create 回傳 None 時拋 DatabaseError。"""
    redis = _InMemoryRedis()
    redis._data["pending_reg:t2"] = json.dumps(
        {"email": "e2@example.com", "username": "u2", "password_hash": "h2"},
    )
    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.create = AsyncMock(return_value=None)
    user_repo.get_by_email = AsyncMock(return_value=None)
    user_repo.get_by_username = AsyncMock(return_value=None)  # username 尚未被使用
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=AsyncMock())

    with pytest.raises(DatabaseError, match="建立帳號失敗"):
        await svc.verify_email("t2")


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    from sqlalchemy.exc import IntegrityError

    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_given_database_error_unique_violation_will_raise_conflict(
    mock_db: AsyncMock,
) -> None:
    """verify_email：save_to_db 包裝的 unique violation 應轉 ConflictError，而非 DB_ERROR 500（M-R2-02）。"""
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
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=AsyncMock())

    with pytest.raises(ConflictError, match="此使用者名稱或 Email 已被使用"):
        await svc.verify_email("t_db_race")

    mock_db.rollback.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_given_database_error_and_email_exists_will_succeed_idempotently(
    mock_db: AsyncMock,
) -> None:
    """verify_email：競態下另一請求已建立同 email 時，rollback 重查後視為冪等成功（M-R2-02）。"""
    redis = _InMemoryRedis()
    redis._data["pending_reg:t_idem"] = json.dumps(
        {"email": "idem@example.com", "username": "idemuser", "password_hash": "h"},
    )
    redis._data["pending_reg_email:idem@example.com"] = "t_idem"
    redis._data["pending_reg_username:idemuser"] = "t_idem"

    role_repo = AsyncMock(spec=UserRoleRepository)
    role_repo.get_default_role = AsyncMock(return_value=SimpleNamespace(id=1))
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.get_by_email = AsyncMock(side_effect=[None, SimpleNamespace(id=1)])
    user_repo.get_by_username = AsyncMock(return_value=None)
    user_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=AsyncMock())

    result = await svc.verify_email("t_idem")

    assert result == {"message": "驗證成功，請至登入頁面登入"}
    mock_db.rollback.assert_awaited_once()
    assert "pending_reg:t_idem" not in redis._data
    assert "pending_reg_email:idem@example.com" not in redis._data
    assert "pending_reg_username:idemuser" not in redis._data


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_given_database_error_and_username_taken_will_raise_conflict(
    mock_db: AsyncMock,
) -> None:
    """verify_email：unique violation 且 username 已被他人使用時拋 ConflictError（M-R2-02）。"""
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
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=AsyncMock())

    with pytest.raises(ConflictError, match="此使用者名稱已被使用"):
        await svc.verify_email("t_user_race")

    mock_db.rollback.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_verify_email_given_ok_will_commit_and_clear_redis(mock_db: AsyncMock) -> None:
    """verify_email：建立使用者、commit、清除 token／email 兩 key。"""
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
    user_repo.get_by_username = AsyncMock(return_value=None)  # username 尚未被使用
    svc = _svc(mock_db, user_repo=user_repo, role_repo=role_repo, redis=redis, email_sender=AsyncMock())

    result = await svc.verify_email("t3")

    assert result == {"message": "驗證成功，請至登入頁面登入"}
    mock_db.commit.assert_awaited_once()
    user_repo.create.assert_awaited_once()
    create_kw = user_repo.create.await_args[0][0]
    assert create_kw["role_id"] == 42
    assert create_kw["is_active"] is True
    assert create_kw["email"] == "ok@example.com"
    assert "pending_reg:t3" not in redis._data
    assert "pending_reg_email:ok@example.com" not in redis._data
    assert "pending_reg_username:okuser" not in redis._data


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_no_pending_email_will_raise_business_error(mock_db: AsyncMock) -> None:
    """resend_verification：Redis 無 email 反查 key 時拋 BusinessError（請重新註冊）。"""
    redis = _InMemoryRedis()
    svc = _svc(
        mock_db,
        user_repo=AsyncMock(spec=UserRepository),
        role_repo=AsyncMock(spec=UserRoleRepository),
        redis=redis,
        email_sender=AsyncMock(),
    )

    with pytest.raises(BusinessError) as exc_info:
        await svc.resend_verification("missing@example.com")

    assert exc_info.value.code == "RESEND_NOT_FOUND"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_email_key_without_token_data_will_cleanup_and_raise(mock_db: AsyncMock) -> None:
    """resend_verification：email 反查存在但 token 已失效時刪除反查 key 並拋 BusinessError。"""
    redis = _InMemoryRedis()
    redis._data["pending_reg_email:ghost@example.com"] = "gone_token"
    # 故意不寫 pending_reg:gone_token

    svc = _svc(
        mock_db,
        user_repo=AsyncMock(spec=UserRepository),
        role_repo=AsyncMock(spec=UserRoleRepository),
        redis=redis,
        email_sender=AsyncMock(),
    )

    with pytest.raises(BusinessError) as exc_info:
        await svc.resend_verification("ghost@example.com")

    assert exc_info.value.code == "RESEND_NOT_FOUND"
    assert "pending_reg_email:ghost@example.com" not in redis._data


@pytest.mark.unit
@pytest.mark.asyncio
async def test_resend_given_ok_will_rotate_token_and_send_email(
    mock_db: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """resend_verification：刪舊寫新 token、重寄驗證信。"""
    monkeypatch.setattr(
        "app.features.auth.services.email_verification_service.secrets.token_urlsafe",
        lambda _n: "new_tok",
    )
    monkeypatch.setattr(
        "app.features.auth.services.email_verification_service.settings.FRONTEND_URL", "https://fe.example/"
    )

    redis = _InMemoryRedis()
    redis._data["pending_reg_email:re@example.com"] = "old_tok"
    redis._data["pending_reg:old_tok"] = json.dumps(
        {"email": "re@example.com", "username": "reuser", "password_hash": "hx"},
    )

    email_sender = AsyncMock()
    svc = _svc(
        mock_db,
        user_repo=AsyncMock(spec=UserRepository),
        role_repo=AsyncMock(spec=UserRoleRepository),
        redis=redis,
        email_sender=email_sender,
    )

    result = await svc.resend_verification("re@example.com")

    assert result == {"message": "已重新寄出驗證信"}
    assert "pending_reg:old_tok" not in redis._data
    assert redis._data.get("pending_reg_email:re@example.com") == "new_tok"
    assert json.loads(redis._data["pending_reg:new_tok"])["username"] == "reuser"

    email_sender.send_verification_email.assert_awaited_once_with(
        to_email="re@example.com",
        verify_link="https://fe.example/verify?token=new_tok",
    )
