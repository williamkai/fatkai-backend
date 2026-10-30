# tests/services/test_chat_room_service.py
"""ChatRoomService 單元測試（Repository／Redis 以 mock，房間/成員以 SimpleNamespace 模擬）。

聚焦 update_room 的房主授權矩陣，以及在線名單讀取端的正值過濾邏輯
（確認 <=0 的殘值不會被算進在線名單）。
"""

from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction

from app.core.exceptions import (
    AccessDeniedError,
    BusinessError,
    ChatRoomBannedError,
    ChatRoomPasswordError,
    ChatRoomPasswordLockedError,
    ConflictError,
    DatabaseError,
    NotFoundError,
    RedisUnavailableError,
)
from app.features.chat.constants import (
    CHAT_PASSWORD_LOCK_SECONDS,
    CHAT_PASSWORD_MAX_FAILURES,
    chat_room_password_failures_key,
)
from app.features.chat.repositories import ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.schemas.chat_room_schema import ChatRoomCreate, ChatRoomUpdate
from app.features.chat.services.chat_room_service import ChatRoomService
from app.shared.constants import RoleName
from app.shared.security import TokenUser, hash_password, verify_password
from app.utils.date_utils import now_utc


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


def _token(user_id: int, *, admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


def _room_row(*, id: int = 1, owner_id: int = 1, is_public: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=id, owner_id=owner_id, is_public=is_public, name="測試房間")


def _svc(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
    room_repo: AsyncMock | None = None,
    member_repo: AsyncMock | None = None,
) -> ChatRoomService:
    return ChatRoomService(
        mock_db,
        room_repo or AsyncMock(spec=ChatRoomRepository),
        member_repo or AsyncMock(spec=ChatRoomMemberRepository),
        mock_redis,
    )


@pytest.mark.parametrize("banned", [False, True], ids=["not-member", "banned-member"])
@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_room_detail_given_non_member_or_banned_will_hide_online_user_ids(banned: bool) -> None:
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=1))
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member = SimpleNamespace(banned_at=now_utc(), display_name="訪客") if banned else None
    member_repo.get_by_room_and_user = AsyncMock(return_value=member)
    member_repo.count_members_by_room_ids = AsyncMock(return_value={1: 2})
    redis = AsyncMock(spec=Redis)
    redis.hgetall = AsyncMock(return_value={"1": "1", "9": "1"})
    service = _svc(AsyncMock(spec=AsyncSession), redis, room_repo, member_repo)

    detail = await service.get_room_detail(_token(2), 1)

    assert detail.online_count == 2
    assert detail.online_user_ids == []
    assert detail.is_member is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_room_detail_given_active_member_will_show_online_user_ids() -> None:
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=1))
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=SimpleNamespace(banned_at=None, display_name="訪客"))
    member_repo.count_members_by_room_ids = AsyncMock(return_value={1: 2})
    redis = AsyncMock(spec=Redis)
    redis.hgetall = AsyncMock(return_value={"1": "1", "9": "1"})
    service = _svc(AsyncMock(spec=AsyncSession), redis, room_repo, member_repo)

    detail = await service.get_room_detail(_token(2), 1)

    assert detail.online_user_ids == [1, 9]
    assert detail.is_member is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_kick_member_uncommitted_given_already_banned_will_raise_conflict_without_update(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=1))
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=SimpleNamespace(user_id=2, banned_at=now_utc()))
    service = _svc(mock_db, mock_redis, room_repo, member_repo)

    with pytest.raises(ConflictError, match="已被封鎖"):
        await service._kick_member_uncommitted(_token(1), 1, 2, target_is_admin=False)

    member_repo.update_instance.assert_not_awaited()


# ── ChatRoomCreate schema（is_public 與 password 互斥）────────────────────────────


@pytest.mark.unit
def test_chat_room_create_given_public_room_with_password_will_raise_validation_error() -> None:
    """ChatRoomCreate：公開房間不可帶密碼——CONTEXT.md「Public room must not carry a password」
    不變量；否則 `{"is_public": true, "password": "pass1234"}` 會成功建立帶 password_hash 的
    Public 房間。"""
    with pytest.raises(ValidationError, match="公開房間不需要設定密碼"):
        ChatRoomCreate.model_validate({"name": "測試房間", "is_public": True, "password": "pass1234"})


@pytest.mark.unit
def test_chat_room_create_given_private_room_without_password_will_raise_validation_error() -> None:
    """ChatRoomCreate：非公開房間必須設定密碼（既有規則）。"""
    with pytest.raises(ValidationError, match="非公開房間必須設定密碼"):
        ChatRoomCreate.model_validate({"name": "測試房間", "is_public": False})


@pytest.mark.unit
def test_chat_room_create_given_private_room_with_password_will_not_raise() -> None:
    """ChatRoomCreate：非公開房間帶密碼是合法組合。"""
    obj_in = ChatRoomCreate.model_validate({"name": "測試房間", "is_public": False, "password": "pass1234"})
    assert obj_in.password == "pass1234"


@pytest.mark.unit
def test_chat_room_create_given_public_room_without_password_will_not_raise() -> None:
    """ChatRoomCreate：公開房間不帶密碼是合法組合。"""
    obj_in = ChatRoomCreate.model_validate({"name": "測試房間", "is_public": True})
    assert obj_in.password is None


# ── ChatRoomUpdate schema（explicit null 一律拒絕，比照 UserUpdateAdmin）────────────────


@pytest.mark.unit
def test_chat_room_update_given_explicit_null_name_will_raise_validation_error() -> None:
    """ChatRoomUpdate：明確傳 name: null 拒絕，跟省略該欄位（不修改）語意不同。"""
    with pytest.raises(ValidationError, match="name 不可設為 null"):
        ChatRoomUpdate.model_validate({"name": None})


@pytest.mark.unit
def test_chat_room_update_given_explicit_null_password_will_raise_validation_error() -> None:
    """ChatRoomUpdate：明確傳 password: null 拒絕。"""
    with pytest.raises(ValidationError, match="password 不可設為 null"):
        ChatRoomUpdate.model_validate({"password": None})


@pytest.mark.unit
def test_chat_room_update_given_omitted_fields_will_not_raise() -> None:
    """ChatRoomUpdate：完全省略欄位（PATCH 不修改）仍合法。"""
    obj_in = ChatRoomUpdate.model_validate({})
    assert obj_in.name is None
    assert obj_in.password is None


# ── update_room ──────────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_room_given_not_owner_will_raise_access_denied(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    """update_room：非房主且非 admin 拒絕，不 commit。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=2))
    svc = _svc(mock_db, mock_redis, room_repo=room_repo)

    with pytest.raises(AccessDeniedError, match="僅房主可修改"):
        await svc.update_room(_token(1), 1, ChatRoomUpdate(name="新名字"))

    room_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_room_given_public_room_with_password_will_raise_business_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """update_room：公開房間不可設定密碼。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=1, is_public=True))
    svc = _svc(mock_db, mock_redis, room_repo=room_repo)

    with pytest.raises(BusinessError, match="公開房間不需要設定密碼"):
        await svc.update_room(_token(1), 1, ChatRoomUpdate(password="secret123"))

    room_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_room_given_owner_name_only_will_update_name(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    """update_room：房主只改名稱，不動密碼欄位。"""
    room = _room_row(owner_id=1)
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=room)
    svc = _svc(mock_db, mock_redis, room_repo=room_repo)

    await svc.update_room(_token(1), 1, ChatRoomUpdate(name="新名字"))

    room_repo.update_instance.assert_awaited_once_with(room, {"name": "新名字"})
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_room_given_admin_non_owner_password_will_hash_and_update(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """update_room：admin 可代房主修改非公開房間密碼，寫入的是雜湊值而非明文。"""
    room = _room_row(owner_id=2, is_public=False)
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=room)
    svc = _svc(mock_db, mock_redis, room_repo=room_repo)

    await svc.update_room(_token(9, admin=True), 1, ChatRoomUpdate(password="new-secret"))

    room_repo.update_instance.assert_awaited_once_with(room, {"password_hash": ANY})
    written = room_repo.update_instance.await_args.args[1]["password_hash"]
    assert written != "new-secret"
    assert verify_password("new-secret", written)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_room_given_no_fields_will_not_call_repo_or_commit(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """update_room：沒有任何欄位時不呼叫 repo、不 commit。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=1))
    svc = _svc(mock_db, mock_redis, room_repo=room_repo)

    await svc.update_room(_token(1), 1, ChatRoomUpdate())

    room_repo.update_instance.assert_not_called()
    mock_db.commit.assert_not_awaited()


# ── set_display_name（TOCTOU race 轉為 409 而非未捕捉 500）───────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_display_name_given_concurrent_integrity_error_will_raise_conflict(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """set_display_name：is_display_name_taken 檢查通過後，另一併發請求搶先寫入同名，
    唯一索引擋下並轉為 ConflictError，而非讓 IntegrityError 直接冒出變成 500。"""
    member = SimpleNamespace(banned_at=None)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=member)
    member_repo.is_display_name_taken = AsyncMock(return_value=False)
    member_repo.update_instance = AsyncMock(side_effect=_raise_db_unique_violation)
    svc = _svc(mock_db, mock_redis, member_repo=member_repo)

    with pytest.raises(ConflictError, match="這個名稱已經有人在用"):
        await svc.set_display_name(_token(1), 1, "搶手暱稱")

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_display_name_given_deleted_room_will_raise_not_found_without_update(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """Room 已刪除時，原成員不可再改 Display Name，回 404 且不寫入、不 commit、不發事件。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=None)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=SimpleNamespace(banned_at=None))
    svc = _svc(mock_db, mock_redis, room_repo=room_repo, member_repo=member_repo)

    with pytest.raises(NotFoundError, match="找不到該聊天室"):
        await svc.set_display_name(_token(1), 1, "新暱稱")

    member_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    assert not mock_redis.publish.called


@pytest.mark.parametrize("password", ["a" * 73, "密" * 25], ids=["ascii-73-bytes", "cjk-75-bytes"])
@pytest.mark.unit
def test_chat_room_password_given_over_72_utf8_bytes_will_raise_validation_error(password: str) -> None:
    """bcrypt 上限是 72 bytes；建立與更新都在輸入驗證階段回 422，不等 Service 才丟未宣告的 400。"""
    with pytest.raises(ValidationError, match="72"):
        ChatRoomCreate.model_validate({"name": "房", "is_public": False, "password": password})
    with pytest.raises(ValidationError, match="72"):
        ChatRoomUpdate.model_validate({"password": password})


@pytest.mark.unit
def test_chat_room_password_given_exactly_72_bytes_will_pass() -> None:
    assert ChatRoomCreate.model_validate({"name": "房", "is_public": False, "password": "a" * 72}).password == "a" * 72
    assert (
        ChatRoomCreate.model_validate({"name": "房", "is_public": False, "password": "密" * 24}).password == "密" * 24
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_over_72_bytes_password_will_raise_password_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """WS join 帶超長密碼時視為密碼錯誤（對應專用 close code），而不是漏出 AuthenticationError。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    private_room = SimpleNamespace(
        id=1, owner_id=1, is_public=False, name="房", password_hash=hash_password("pass1234")
    )
    room_repo.get_by_id = AsyncMock(return_value=private_room)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=None)
    _stub_password_throttle(mock_redis)
    svc = _svc(mock_db, mock_redis, room_repo=room_repo, member_repo=member_repo)

    with pytest.raises(ChatRoomPasswordError):
        await svc.authorize_and_join(_token(2), 1, "a" * 73)

    member_repo.create.assert_not_awaited()


def _stub_password_throttle(mock_redis: AsyncMock, *, failures: int = 0) -> MagicMock:
    """模擬密碼失敗節流用到的 Redis 呼叫（GET 計數、DEL 清除、pipeline INCR＋EXPIRE）；回傳 pipeline 供斷言。
    redis-py 的 pipeline()／pipe.incr()／pipe.expire() 皆為同步呼叫（只有 execute() 是 async），故用 MagicMock。"""
    mock_redis.get = AsyncMock(return_value=str(failures) if failures else None)
    mock_redis.delete = AsyncMock(return_value=1)
    pipe = MagicMock(spec=Pipeline)
    pipe.execute = AsyncMock(return_value=[1, True])
    pipe.__aenter__ = AsyncMock(return_value=pipe)
    pipe.__aexit__ = AsyncMock(return_value=False)
    mock_redis.pipeline = MagicMock(return_value=pipe)
    return pipe


def _join_svc(
    mock_db: AsyncMock, mock_redis: AsyncMock, *, room: SimpleNamespace, member: SimpleNamespace | None
) -> tuple[ChatRoomService, AsyncMock]:
    _stub_password_throttle(mock_redis)
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=room)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=member)
    nested = AsyncMock(spec=AsyncSessionTransaction)
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=None)
    mock_db.begin_nested = MagicMock(return_value=nested)
    return _svc(mock_db, mock_redis, room_repo=room_repo, member_repo=member_repo), member_repo


def _public_room() -> SimpleNamespace:
    return SimpleNamespace(id=1, owner_id=1, is_public=True, name="房", password_hash=None)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_first_join_will_create_member_commit_and_broadcast(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """第一次連線建立成員紀錄、commit，並廣播成員清單變動。"""
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_public_room(), member=None)

    await svc.authorize_and_join(_token(2), 1, None)

    member_repo.create.assert_awaited_once_with({"room_id": 1, "user_id": 2})
    mock_db.commit.assert_awaited_once()
    assert mock_redis.publish.called


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_room_deleted_before_first_join_lock_will_raise_not_found(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """首次加入前的列鎖重讀發現 Room 已軟刪，不得建立成員。"""
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_public_room(), member=None)
    svc.room_repo.get_by_id_for_share = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError):
        await svc.authorize_and_join(_token(2), 1, None)

    member_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_existing_member_will_not_create_or_broadcast(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """重複連線不再建立成員，也不重複廣播。"""
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_public_room(), member=SimpleNamespace(banned_at=None))

    await svc.authorize_and_join(_token(2), 1, None)

    member_repo.create.assert_not_awaited()
    assert not mock_redis.publish.called


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_banned_member_will_raise_banned_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_public_room(), member=SimpleNamespace(banned_at=now_utc()))

    with pytest.raises(ChatRoomBannedError):
        await svc.authorize_and_join(_token(2), 1, None)

    member_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_banned_privileged_admin_will_bypass_ban_check(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """Admin 略過 Private 密碼與 banned 檢查（管理需要），見 CONTEXT.md。"""
    room = SimpleNamespace(id=1, owner_id=9, is_public=False, name="房", password_hash=hash_password("pass1234"))
    svc, _ = _join_svc(mock_db, mock_redis, room=room, member=SimpleNamespace(banned_at=now_utc()))

    assert await svc.authorize_and_join(_token(2, admin=True), 1, None) is room


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_private_room_wrong_password_will_raise_before_creating_member(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    room = SimpleNamespace(id=1, owner_id=9, is_public=False, name="房", password_hash=hash_password("pass1234"))
    svc, member_repo = _join_svc(mock_db, mock_redis, room=room, member=None)

    with pytest.raises(ChatRoomPasswordError):
        await svc.authorize_and_join(_token(2), 1, "wrong1234")

    member_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_race_loser_and_winner_was_banned_will_raise_banned_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """搶第一次加入的落敗連線，在對方成員列已被 Ban 時，不可視為加入成功。"""
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_public_room(), member=None)
    member_repo.get_by_room_and_user = AsyncMock(side_effect=[None, SimpleNamespace(banned_at=now_utc())])
    member_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)

    with pytest.raises(ChatRoomBannedError):
        await svc.authorize_and_join(_token(2), 1, None)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_non_unique_integrity_error_and_no_member_row_will_reraise(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """IntegrityError 不是唯一衝突（重讀不到成員列，例如 FK 違規）時不可回成功，須重新拋出。"""
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_public_room(), member=None)
    member_repo.get_by_room_and_user = AsyncMock(side_effect=[None, None])
    member_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)

    with pytest.raises(DatabaseError):
        await svc.authorize_and_join(_token(2), 1, None)

    mock_db.commit.assert_not_awaited()
    assert not mock_redis.publish.called


# ── 在線名單讀取（<=0 的殘值不可被算進在線）─────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_online_user_ids_given_zero_or_negative_value_will_be_filtered_out(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """_mark_offline 刻意不刪除 <=0 的 field，讀取端必須自行過濾，不能再用 HKEYS。"""
    mock_redis.hgetall = AsyncMock(return_value={"1": "2", "2": "0", "3": "-1"})
    svc = _svc(mock_db, mock_redis)

    online_user_ids = await svc.get_online_user_ids(1)

    assert online_user_ids == [1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_batch_online_counts_given_zero_or_negative_value_will_not_be_counted(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """批次計數同樣要過濾 <=0 的殘值，不能再用 HLEN。"""
    # redis-py 的 pipeline()／pipe.hgetall() 皆為同步呼叫（只有 execute() 是 async），
    # 故用 MagicMock 而非 AsyncMock，避免產生從未被 await 的 coroutine。
    pipe = MagicMock(spec=Pipeline)
    pipe.execute = AsyncMock(return_value=[{"1": "1", "2": "0"}, {"3": "-1"}])
    mock_redis.pipeline = MagicMock(return_value=pipe)
    svc = _svc(mock_db, mock_redis)

    counts = await svc._batch_online_counts([10, 20])

    assert counts == {10: 1, 20: 0}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_release_transaction_given_open_read_transaction_will_rollback_to_return_connection(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """既有成員握手只做唯讀查詢，進入長連線等待前必須結束 transaction 才會歸還 pool connection。"""
    svc = _svc(mock_db, mock_redis)

    await svc.release_transaction()

    mock_db.rollback.assert_awaited_once()


# ── 私人房間密碼失敗節流────────────────────────────────────────────────────────────


def _private_room() -> SimpleNamespace:
    return SimpleNamespace(id=1, owner_id=9, is_public=False, name="房", password_hash=hash_password("pass1234"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_wrong_password_will_count_failure_with_ttl(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    svc, _ = _join_svc(mock_db, mock_redis, room=_private_room(), member=None)
    pipe = _stub_password_throttle(mock_redis)

    with pytest.raises(ChatRoomPasswordError):
        await svc.authorize_and_join(_token(2), 1, "wrong1234")

    key = chat_room_password_failures_key(1, 2)
    pipe.incr.assert_called_once_with(key)
    pipe.expire.assert_called_once_with(key, CHAT_PASSWORD_LOCK_SECONDS)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_failures_reached_limit_will_lock_even_with_correct_password(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_private_room(), member=None)
    pipe = _stub_password_throttle(mock_redis, failures=CHAT_PASSWORD_MAX_FAILURES)

    with pytest.raises(ChatRoomPasswordLockedError):
        await svc.authorize_and_join(_token(2), 1, "pass1234")

    pipe.incr.assert_not_called()
    member_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_correct_password_after_failures_will_clear_counter(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    svc, _ = _join_svc(mock_db, mock_redis, room=_private_room(), member=None)
    _stub_password_throttle(mock_redis, failures=CHAT_PASSWORD_MAX_FAILURES - 1)

    await svc.authorize_and_join(_token(2), 1, "pass1234")

    mock_redis.delete.assert_awaited_once_with(chat_room_password_failures_key(1, 2))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_owner_will_skip_password_throttle(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    room = SimpleNamespace(id=1, owner_id=2, is_public=False, name="房", password_hash=hash_password("pass1234"))
    svc, _ = _join_svc(mock_db, mock_redis, room=room, member=SimpleNamespace(banned_at=None))
    _stub_password_throttle(mock_redis, failures=CHAT_PASSWORD_MAX_FAILURES)

    assert await svc.authorize_and_join(_token(2), 1, None) is room


@pytest.mark.unit
@pytest.mark.asyncio
async def test_authorize_and_join_given_redis_unavailable_will_fail_closed(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    svc, member_repo = _join_svc(mock_db, mock_redis, room=_private_room(), member=None)
    mock_redis.get = AsyncMock(side_effect=RedisError("down"))

    with pytest.raises(RedisUnavailableError):
        await svc.authorize_and_join(_token(2), 1, "pass1234")

    member_repo.create.assert_not_awaited()
