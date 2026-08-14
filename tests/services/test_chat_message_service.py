# tests/services/test_chat_message_service.py
"""ChatMessageService 單元測試（Repository／Redis 以 mock，訊息/成員以 SimpleNamespace 模擬）。

聚焦編輯／刪除的擁有者與封鎖成員授權矩陣（deep-code-review M-01 迴歸測試）。
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.features.chat.constants import CHAT_MESSAGE_EDIT_WINDOW_MINUTES
from app.features.chat.repositories import ChatMessageRepository, ChatRoomMemberRepository, ChatRoomRepository
from app.features.chat.schemas.chat_message_schema import ChatMessageUpdate
from app.features.chat.services.chat_message_service import ChatMessageService
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


def _token(user_id: int, *, admin: bool = False) -> TokenUser:
    role = RoleName.ADMIN if admin else RoleName.USER
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role, active_modules=[])


def _message_row(
    *,
    id: int = 1,
    room_id: int = 1,
    user_id: int = 1,
    content: str = "hello",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> SimpleNamespace:
    created = created_at if created_at is not None else now_utc()
    return SimpleNamespace(
        id=id,
        room_id=room_id,
        user_id=user_id,
        content=content,
        created_at=created,
        updated_at=updated_at if updated_at is not None else created,
    )


def _room_row(*, id: int = 1, owner_id: int = 1, is_public: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=id, owner_id=owner_id, is_public=is_public)


def _member_row(
    *, room_id: int = 1, user_id: int = 1, display_name: str | None = "暱稱", banned_at: datetime | None = None
) -> SimpleNamespace:
    return SimpleNamespace(room_id=room_id, user_id=user_id, display_name=display_name, banned_at=banned_at)


def _svc(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
    message_repo: AsyncMock | None = None,
    member_repo: AsyncMock | None = None,
    room_repo: AsyncMock | None = None,
) -> ChatMessageService:
    # AsyncMock(spec=Redis) 不會自動把 publish 判定成 async（redis-py 的指令是動態產生，
    # 無法被 spec 內省偵測到），比照既有 test_permission_epoch_service.py 的作法明確指定。
    mock_redis.publish = AsyncMock()
    return ChatMessageService(
        mock_db,
        message_repo or AsyncMock(spec=ChatMessageRepository),
        member_repo or AsyncMock(spec=ChatRoomMemberRepository),
        room_repo or AsyncMock(spec=ChatRoomRepository),
        mock_redis,
    )


# ── update_message ──────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_message_given_not_owner_will_raise_access_denied(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """update_message：非本人訊息拒絕，且不查成員狀態、不 commit。"""
    message = _message_row(user_id=2)
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=message)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo)

    with pytest.raises(AccessDeniedError, match="無權編輯"):
        await svc.update_message(_token(1), 1, message.id, ChatMessageUpdate(content="改"))

    member_repo.get_by_room_and_user.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_message_given_banned_member_will_raise_access_denied(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """M-01 迴歸：被封鎖的本人不可編輯自己的訊息（原本只檢查擁有者，未檢查 banned_at）。"""
    message = _message_row(user_id=1)
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=message)
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row())
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=_member_row(banned_at=now_utc()))
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    with pytest.raises(AccessDeniedError, match="您尚未加入"):
        await svc.update_message(_token(1), 1, message.id, ChatMessageUpdate(content="改"))

    mock_db.commit.assert_not_awaited()
    mock_redis.publish.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_message_given_edit_window_expired_will_raise_business_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """update_message：超過編輯時間窗拒絕。"""
    old_time = now_utc() - timedelta(minutes=CHAT_MESSAGE_EDIT_WINDOW_MINUTES + 1)
    message = _message_row(user_id=1, created_at=old_time)
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=message)
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row())
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=_member_row())
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    with pytest.raises(BusinessError, match="僅能在發送後"):
        await svc.update_message(_token(1), 1, message.id, ChatMessageUpdate(content="改"))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_message_given_active_owner_within_window_will_update_and_publish(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """update_message：本人、未封鎖、時間窗內可編輯，恰好 commit 一次並廣播 message_updated。"""
    message = _message_row(user_id=1, content="舊內容")
    updated = _message_row(user_id=1, content="新內容")
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=message)
    message_repo.update_instance = AsyncMock(return_value=updated)
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row())
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=_member_row(display_name="小明"))
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    result = await svc.update_message(_token(1), 1, message.id, ChatMessageUpdate(content="新內容"))

    message_repo.update_instance.assert_awaited_once_with(message, {"content": "新內容"})
    mock_db.commit.assert_awaited_once()
    mock_redis.publish.assert_awaited_once()
    assert result.content == "新內容"
    assert result.display_name == "小明"


# ── delete_message ──────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_given_not_owner_and_not_privileged_will_raise_access_denied(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """delete_message：非本人且非房主/admin 拒絕。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=99))
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=_message_row(user_id=2))
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, room_repo=room_repo)

    with pytest.raises(AccessDeniedError, match="無權刪除"):
        await svc.delete_message(_token(1), 1, 1)

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_given_banned_self_delete_will_raise_access_denied(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """M-01 迴歸：被封鎖的本人不可刪除自己的訊息（原本完全沒有成員狀態檢查）。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=99))
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=_message_row(user_id=1))
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=_member_row(banned_at=now_utc()))
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    with pytest.raises(AccessDeniedError, match="您尚未加入"):
        await svc.delete_message(_token(1), 1, 1)

    message_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_given_active_owner_will_delete(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    """delete_message：本人且未封鎖可刪除自己的訊息。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=99))
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=_message_row(user_id=1))
    message_repo.soft_delete = AsyncMock(return_value=True)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=_member_row())
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    result = await svc.delete_message(_token(1), 1, 1)

    assert result is True
    message_repo.soft_delete.assert_awaited_once_with(1)
    mock_db.commit.assert_awaited_once()
    mock_redis.publish.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_given_room_owner_will_delete_others_message_without_membership_check(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """delete_message：房主代刪他人訊息不需要自己是有效成員（is_privileged 分支跳過封鎖檢查）。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=1))
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=_message_row(user_id=2))
    message_repo.soft_delete = AsyncMock(return_value=True)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    result = await svc.delete_message(_token(1), 1, 1)

    assert result is True
    member_repo.get_by_room_and_user.assert_not_called()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_given_admin_will_delete_others_message(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    """delete_message：admin 代刪他人訊息，即使不是房主。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=99))
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=_message_row(user_id=2))
    message_repo.soft_delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, room_repo=room_repo)

    result = await svc.delete_message(_token(1, admin=True), 1, 1)

    assert result is True
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_given_repo_returns_false_will_raise_not_found(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """delete_message：soft_delete 在競態中發現目標已消失時不得 commit。"""
    room_repo = AsyncMock(spec=ChatRoomRepository)
    room_repo.get_by_id = AsyncMock(return_value=_room_row(owner_id=99))
    message_repo = AsyncMock(spec=ChatMessageRepository)
    message_repo.get_by_id = AsyncMock(return_value=_message_row(user_id=1))
    message_repo.soft_delete = AsyncMock(return_value=False)
    member_repo = AsyncMock(spec=ChatRoomMemberRepository)
    member_repo.get_by_room_and_user = AsyncMock(return_value=_member_row())
    svc = _svc(mock_db, mock_redis, message_repo=message_repo, member_repo=member_repo, room_repo=room_repo)

    with pytest.raises(NotFoundError, match="找不到該訊息"):
        await svc.delete_message(_token(1), 1, 1)

    mock_db.commit.assert_not_awaited()
