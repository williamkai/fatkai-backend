# tests/services/test_comment_service.py
"""CommentService 單元測試（Repository／Redis 以 mock，留言以 SimpleNamespace 模擬）。

聚焦擁有權授權矩陣、巢狀回覆限制、匿名化語意。
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.core.exceptions import AccessDeniedError, BusinessError, NotFoundError
from app.features.note.constants import COMMENT_REPLIES_MAX_PER_THREAD
from app.features.note.repositories import CommentRepository, NoteRepository
from app.features.note.schemas.comment_schema import CommentCreate, CommentUpdate
from app.features.note.services.comment_service import CommentService
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from app.utils.date_utils import now_utc


def _token(user_id: int, *, role_name: RoleName = RoleName.USER) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=role_name, active_modules=[])


def _note_row(*, user_id: int) -> SimpleNamespace:
    return SimpleNamespace(user_id=user_id)


def _comment_row(
    *,
    id: int = 1,
    note_id: int = 1,
    user_id: int = 1,
    parent_comment_id: int | None = None,
    content: str = "hello",
    is_anonymous: bool = False,
    deleted_at: datetime | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=id,
        note_id=note_id,
        user_id=user_id,
        parent_comment_id=parent_comment_id,
        content=content,
        is_anonymous=is_anonymous,
        deleted_at=deleted_at,
        created_at=now_utc(),
        updated_at=now_utc(),
    )


def _svc(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
    comment_repo: AsyncMock | None = None,
    note_repo: AsyncMock | None = None,
) -> CommentService:
    # AsyncMock(spec=Redis) 不會自動把 publish 判定成 async，比照 test_chat_message_service.py 的作法明確指定。
    mock_redis.publish = AsyncMock(spec=Redis.publish)
    return CommentService(
        mock_db,
        comment_repo or AsyncMock(spec=CommentRepository),
        note_repo or AsyncMock(spec=NoteRepository),
        mock_redis,
    )


# ── create_comment_uncommitted ────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_no_parent_will_create_top_level(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    comment_repo = AsyncMock(spec=CommentRepository)
    created = _comment_row(id=10, parent_comment_id=None)
    comment_repo.create = AsyncMock(return_value=created)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    result = await svc.create_comment_uncommitted(1, user_id=1, obj_in=CommentCreate(content="hi"))

    assert result is created
    comment_repo.get_by_id.assert_not_called()
    comment_repo.create.assert_awaited_once()
    call_data = comment_repo.create.await_args.args[0]
    assert call_data["parent_comment_id"] is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_valid_top_level_parent_will_create_reply(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    parent = _comment_row(id=5, note_id=1, parent_comment_id=None)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=parent)
    comment_repo.count_replies = AsyncMock(return_value=0)
    comment_repo.create = AsyncMock(return_value=_comment_row(id=11, parent_comment_id=5))
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    await svc.create_comment_uncommitted(1, user_id=2, obj_in=CommentCreate(content="reply", parent_comment_id=5))

    call_data = comment_repo.create.await_args.args[0]
    assert call_data["parent_comment_id"] == 5


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_thread_reply_limit_reached_will_raise_business_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """單串回覆數有上限，避免免登入公開列表一次載入無界回覆。"""
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=_comment_row(id=5, note_id=1, parent_comment_id=None))
    comment_repo.count_replies = AsyncMock(return_value=COMMENT_REPLIES_MAX_PER_THREAD)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(BusinessError, match="回覆已達上限"):
        await svc.create_comment_uncommitted(1, user_id=2, obj_in=CommentCreate(content="r", parent_comment_id=5))

    comment_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_missing_parent_will_raise_not_found(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(NotFoundError, match="回覆對象不存在"):
        await svc.create_comment_uncommitted(1, user_id=1, obj_in=CommentCreate(content="hi", parent_comment_id=99))

    comment_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_parent_from_other_note_will_raise_business_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    parent = _comment_row(id=5, note_id=999, parent_comment_id=None)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=parent)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(BusinessError, match="須與留言屬於同一篇筆記"):
        await svc.create_comment_uncommitted(1, user_id=1, obj_in=CommentCreate(content="hi", parent_comment_id=5))

    comment_repo.create.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_nested_reply_will_raise_business_error(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """回覆對象本身已是回覆（parent_comment_id 非 null）→ 不支援巢狀回覆。"""
    reply = _comment_row(id=6, note_id=1, parent_comment_id=5)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=reply)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(BusinessError, match="不支援巢狀回覆"):
        await svc.create_comment_uncommitted(1, user_id=1, obj_in=CommentCreate(content="hi", parent_comment_id=6))

    comment_repo.create.assert_not_called()


# ── update_comment_uncommitted ────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_comment_given_owner_will_update_content(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    comment = _comment_row(id=1, note_id=1, user_id=1)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    updated = _comment_row(id=1, note_id=1, user_id=1, content="改過了")
    comment_repo.update_instance = AsyncMock(return_value=updated)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    result = await svc.update_comment_uncommitted(1, 1, _token(1), CommentUpdate(content="改過了"))

    assert result.content == "改過了"
    comment_repo.update_instance.assert_awaited_once_with(comment, {"content": "改過了"})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_comment_given_not_owner_will_raise_access_denied(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    comment = _comment_row(id=1, note_id=1, user_id=2)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(AccessDeniedError, match="無權操作此留言"):
        await svc.update_comment_uncommitted(1, 1, _token(1), CommentUpdate(content="改過了"))

    comment_repo.update_instance.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_comment_given_wrong_note_id_will_raise_not_found(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    comment = _comment_row(id=1, note_id=1, user_id=1)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(NotFoundError, match="找不到該留言"):
        await svc.update_comment_uncommitted(999, 1, _token(1), CommentUpdate(content="改過了"))


# ── delete_comment ──────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_comment_given_owner_will_soft_delete_and_publish(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    comment = _comment_row(id=1, note_id=1, user_id=1)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    comment_repo.soft_delete = AsyncMock(return_value=True)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    result = await svc.delete_comment(1, 1, _token(1))

    assert result is True
    comment_repo.soft_delete.assert_awaited_once_with(1)
    mock_db.commit.assert_awaited_once()
    mock_redis.publish.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_comment_given_not_owner_will_raise_access_denied_without_side_effects(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    comment = _comment_row(id=1, note_id=1, user_id=2)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=_note_row(user_id=99))
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo, note_repo=note_repo)

    with pytest.raises(AccessDeniedError, match="無權操作此留言"):
        await svc.delete_comment(1, 1, _token(1))

    comment_repo.soft_delete.assert_not_called()
    mock_db.commit.assert_not_awaited()
    mock_redis.publish.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_comment_given_note_owner_not_comment_owner_will_soft_delete(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """筆記作者可代刪他人在自己筆記下的留言，比照 chat 房主代刪訊息的設計。"""
    comment = _comment_row(id=1, note_id=1, user_id=2)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    comment_repo.soft_delete = AsyncMock(return_value=True)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_by_id = AsyncMock(return_value=_note_row(user_id=1))
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo, note_repo=note_repo)

    result = await svc.delete_comment(1, 1, _token(1))

    assert result is True
    comment_repo.soft_delete.assert_awaited_once_with(1)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_comment_given_admin_not_comment_owner_will_soft_delete_without_querying_note(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """admin 可代刪任何留言；is_admin 短路判斷，不需要查筆記歸屬。"""
    comment = _comment_row(id=1, note_id=1, user_id=2)
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=comment)
    comment_repo.soft_delete = AsyncMock(return_value=True)
    note_repo = AsyncMock(spec=NoteRepository)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo, note_repo=note_repo)

    result = await svc.delete_comment(1, 1, _token(99, role_name=RoleName.ADMIN))

    assert result is True
    comment_repo.soft_delete.assert_awaited_once_with(1)
    note_repo.get_by_id.assert_not_called()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_comment_given_missing_will_raise_not_found(mock_db: AsyncMock, mock_redis: AsyncMock) -> None:
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.get_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    with pytest.raises(NotFoundError, match="找不到該留言"):
        await svc.delete_comment(1, 1, _token(1))


# ── list_my_comment_ids ────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_my_comment_ids_given_user_and_note_will_delegate_to_repository(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.list_owned_comment_ids = AsyncMock(return_value=[1, 2, 3])
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo)

    result = await svc.list_my_comment_ids(1, _token(7))

    assert result == [1, 2, 3]
    comment_repo.list_owned_comment_ids.assert_awaited_once_with(note_id=1, user_id=7)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_my_comment_ids_given_note_not_public_will_return_empty(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """Note 已轉私人、下架或刪除時回空陣列，不查也不回傳既有留言 ID。"""
    comment_repo = AsyncMock(spec=CommentRepository)
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, mock_redis, comment_repo=comment_repo, note_repo=note_repo)

    assert await svc.list_my_comment_ids(1, _token(7)) == []
    comment_repo.list_owned_comment_ids.assert_not_awaited()
