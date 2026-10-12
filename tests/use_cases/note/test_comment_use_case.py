# tests/use_cases/note/test_comment_use_case.py
"""CommentUseCase 單元測試（可留言性檢查、author_uuid／nickname 遮罩、WS 推播）。

deep-code-review M-02（author_uuid 缺欄位）／M-03（零測試覆蓋）迴歸測試。
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import NotFoundError
from app.features.note.constants import CommentEventType, note_comments_channel
from app.features.note.repositories import CommentRepository, NoteRepository
from app.features.note.schemas.comment_schema import CommentCreate, CommentListParams, CommentUpdate
from app.features.note.services import CommentService
from app.features.user.repositories import PublicUserIdentity, UserRepository
from app.shared.constants import RoleName
from app.shared.security import TokenUser
from app.use_cases.note.comment_use_case import CommentUseCase
from app.utils.date_utils import now_utc


def _token(user_id: int) -> TokenUser:
    return TokenUser(user_id=user_id, user_uuid="u", jti="test-jti", role_name=RoleName.USER, active_modules=[])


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


def _use_case(
    mock_db: AsyncMock,
    mock_redis: AsyncMock,
    *,
    note_repo: AsyncMock | None = None,
    comment_repo: AsyncMock | None = None,
    comment_service: AsyncMock | None = None,
    user_repo: AsyncMock | None = None,
) -> CommentUseCase:
    mock_redis.publish = AsyncMock()
    return CommentUseCase(
        mock_db,
        note_repo or AsyncMock(spec=NoteRepository),
        comment_repo or AsyncMock(spec=CommentRepository),
        comment_service or AsyncMock(spec=CommentService),
        user_repo or AsyncMock(spec=UserRepository),
        mock_redis,
    )


# ── create_comment ──────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_note_not_public_will_raise_not_found_without_creating(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=None)
    comment_service = AsyncMock(spec=CommentService)
    use_case = _use_case(mock_db, mock_redis, note_repo=note_repo, comment_service=comment_service)

    with pytest.raises(NotFoundError, match="尚未公開"):
        await use_case.create_comment(1, _token(1), CommentCreate(content="hi"))

    comment_service.create_comment_uncommitted.assert_not_called()
    mock_db.commit.assert_not_awaited()
    mock_redis.publish.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_non_anonymous_will_publish_with_author_uuid_and_nickname(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=SimpleNamespace(id=1))
    created = _comment_row(id=10, user_id=1, is_anonymous=False)
    comment_service = AsyncMock(spec=CommentService)
    comment_service.create_comment_uncommitted = AsyncMock(return_value=created)
    user_repo = AsyncMock(spec=UserRepository)
    author_uuid = uuid4()
    user_repo.map_public_identity_by_user_ids = AsyncMock(
        return_value={1: PublicUserIdentity(user_uuid=author_uuid, nickname="凱哥")}
    )
    use_case = _use_case(mock_db, mock_redis, note_repo=note_repo, comment_service=comment_service, user_repo=user_repo)

    result = await use_case.create_comment(1, _token(1), CommentCreate(content="hi"))

    assert result.author_uuid == author_uuid
    assert result.author_nickname == "凱哥"
    mock_db.commit.assert_awaited_once()
    mock_redis.publish.assert_awaited_once()
    channel = mock_redis.publish.await_args.args[0]
    assert channel == note_comments_channel(1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_comment_given_anonymous_will_publish_with_null_identity(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=SimpleNamespace(id=1))
    created = _comment_row(id=10, user_id=1, is_anonymous=True)
    comment_service = AsyncMock(spec=CommentService)
    comment_service.create_comment_uncommitted = AsyncMock(return_value=created)
    user_repo = AsyncMock(spec=UserRepository)
    use_case = _use_case(mock_db, mock_redis, note_repo=note_repo, comment_service=comment_service, user_repo=user_repo)

    result = await use_case.create_comment(1, _token(1), CommentCreate(content="hi", is_anonymous=True))

    assert result.author_uuid is None
    assert result.author_nickname is None
    user_repo.map_public_identity_by_user_ids.assert_not_called()


# ── update_comment ──────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_comment_given_owned_comment_will_publish_updated_event(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    updated = _comment_row(id=1, user_id=1, content="改過了")
    comment_service = AsyncMock(spec=CommentService)
    comment_service.update_comment_uncommitted = AsyncMock(return_value=updated)
    user_repo = AsyncMock(spec=UserRepository)
    user_repo.map_public_identity_by_user_ids = AsyncMock(
        return_value={1: PublicUserIdentity(user_uuid=uuid4(), nickname="凱哥")}
    )
    use_case = _use_case(mock_db, mock_redis, comment_service=comment_service, user_repo=user_repo)

    result = await use_case.update_comment(1, 1, _token(1), CommentUpdate(content="改過了"))

    assert result.content == "改過了"
    mock_db.commit.assert_awaited_once()
    mock_redis.publish.assert_awaited_once()
    payload = mock_redis.publish.await_args.args[1]
    assert CommentEventType.UPDATED.value in payload


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_comment_given_note_no_longer_public_will_raise_not_found_without_publish(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """H-001：Note 轉私人／下架／刪除後，留言修改被拒且不推播內容給既有 WS 連線。"""
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=None)
    comment_service = AsyncMock(spec=CommentService)
    use_case = _use_case(mock_db, mock_redis, note_repo=note_repo, comment_service=comment_service)

    with pytest.raises(NotFoundError):
        await use_case.update_comment(1, 1, _token(1), CommentUpdate(content="洩漏"))

    comment_service.update_comment_uncommitted.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
    mock_redis.publish.assert_not_awaited()


# ── list_comments ───────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_comments_given_replies_and_anonymous_authors_will_group_and_mask_identity(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=SimpleNamespace(id=1))
    top = _comment_row(id=1, user_id=1, is_anonymous=False)
    reply_named = _comment_row(id=2, user_id=2, parent_comment_id=1, is_anonymous=False)
    reply_anon = _comment_row(id=3, user_id=1, parent_comment_id=1, is_anonymous=True)

    from app.shared.types import PaginationResult

    comment_repo = AsyncMock(spec=CommentRepository)
    comment_repo.list_top_level_by_note = AsyncMock(
        return_value=PaginationResult(items=[top], total=1, page=1, per_page=20, total_pages=1)
    )
    comment_repo.list_replies_by_parent_ids = AsyncMock(return_value=[reply_named, reply_anon])

    user_repo = AsyncMock(spec=UserRepository)
    identity_uuid_1 = uuid4()
    identity_uuid_2 = uuid4()
    user_repo.map_public_identity_by_user_ids = AsyncMock(
        return_value={
            1: PublicUserIdentity(user_uuid=identity_uuid_1, nickname="使用者1"),
            2: PublicUserIdentity(user_uuid=identity_uuid_2, nickname="使用者2"),
        }
    )
    use_case = _use_case(mock_db, mock_redis, note_repo=note_repo, comment_repo=comment_repo, user_repo=user_repo)

    result = await use_case.list_comments(1, CommentListParams())

    assert len(result.items) == 1
    thread = result.items[0]
    assert thread.comment.author_uuid == identity_uuid_1
    assert len(thread.replies) == 2
    named_reply = next(r for r in thread.replies if r.id == 2)
    anon_reply = next(r for r in thread.replies if r.id == 3)
    assert named_reply.author_uuid == identity_uuid_2
    assert anon_reply.author_uuid is None
    assert anon_reply.author_nickname is None
    # 匿名留言者不應出現在 identity 查詢的 user_id 清單中
    queried_ids = set(user_repo.map_public_identity_by_user_ids.await_args.args[0])
    assert queried_ids == {1, 2}


# ── ensure_commentable_note ────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_commentable_note_given_note_id_will_delegate_to_note_repo(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    note_repo = AsyncMock(spec=NoteRepository)
    note_repo.get_public_by_id = AsyncMock(return_value=SimpleNamespace(id=1))
    use_case = _use_case(mock_db, mock_redis, note_repo=note_repo)

    await use_case.ensure_commentable_note(1)

    note_repo.get_public_by_id.assert_awaited_once_with(1)


# ── release_transaction ────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_release_transaction_given_active_session_will_rollback_to_return_connection(
    mock_db: AsyncMock, mock_redis: AsyncMock
) -> None:
    """C1：留言 WS 通過檢查後必須結束唯讀 transaction，才不會在連線期間佔住 DB connection。"""
    use_case = _use_case(mock_db, mock_redis)

    await use_case.release_transaction()

    mock_db.rollback.assert_awaited_once()
    mock_db.commit.assert_not_awaited()
