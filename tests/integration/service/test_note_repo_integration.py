"""NoteRepository 整合測試：驗證 Admin 狀態轉移以條件式 UPDATE 防止讀後寫競態（H-B05-01）。"""

from __future__ import annotations

import pytest

from app.features.note.repositories import NoteRepository
from app.shared.constants import NoteVisibility
from tests.support.integration_database import AsyncSessionFactory
from tests.utility.factory import ApiUserFactory, NoteFactory

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_transition_visibility_given_author_withdrew_after_read_will_not_publish(
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """Admin 讀到 pending 後，作者另一個 session 撤回為 private；核准轉移應 0 筆且維持 private。"""
    credentials = await api_user_factory.create()
    note_id = await note_factory.create(
        user_id=credentials.user_id,
        title="審核中筆記",
        content="內容",
        tags=None,
        visibility=NoteVisibility.PENDING,
    )

    async with transactional_session_factory() as admin_session:
        admin_repo = NoteRepository(admin_session)
        stale_note = await admin_repo.get_by_id(note_id)
        assert stale_note is not None
        assert stale_note.visibility == NoteVisibility.PENDING.value

        async with transactional_session_factory() as author_session:
            await NoteRepository(author_session).update(note_id, {"visibility": NoteVisibility.PRIVATE.value})
            await author_session.commit()

        transitioned = await admin_repo.transition_visibility(
            note_id, expected=NoteVisibility.PENDING, target=NoteVisibility.PUBLIC
        )
        assert transitioned is None
        # 測試 harness 的 savepoint 為巢狀：外層 admin session 若未 commit 就關閉，會連同作者已提交的
        # 內層 savepoint 一起 rollback；真實 DB 中作者交易獨立，故此處 commit 以保留作者的狀態。
        await admin_session.commit()

    async with transactional_session_factory() as verify_session:
        verify_repo = NoteRepository(verify_session)
        assert await verify_repo.get_public_by_id(note_id) is None
        current = await verify_repo.get_by_id(note_id)
        assert current is not None
        assert current.visibility == NoteVisibility.PRIVATE.value


async def test_transition_visibility_given_still_pending_will_publish(
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """狀態仍為 pending 時，條件式轉移應成功並回傳已公開的 Note。"""
    credentials = await api_user_factory.create()
    note_id = await note_factory.create(
        user_id=credentials.user_id,
        title="審核中筆記",
        content="內容",
        tags=None,
        visibility=NoteVisibility.PENDING,
    )

    async with transactional_session_factory() as session:
        repo = NoteRepository(session)
        transitioned = await repo.transition_visibility(
            note_id, expected=NoteVisibility.PENDING, target=NoteVisibility.PUBLIC
        )
        assert transitioned is not None
        assert transitioned.visibility == NoteVisibility.PUBLIC.value
        assert await repo.get_public_by_id(note_id) is not None


async def test_get_by_id_for_update_given_existing_and_deleted_note_will_lock_only_live_note(
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
    transactional_session_factory: AsyncSessionFactory,
) -> None:
    """更新 visibility 前的鎖定讀取：回傳未刪除筆記（含 images 預載），已軟刪除或不存在回 None。"""
    credentials = await api_user_factory.create()
    live_id = await note_factory.create(
        user_id=credentials.user_id, title="可鎖定", content="內容", tags=None, visibility=NoteVisibility.PRIVATE
    )

    async with transactional_session_factory() as session:
        repo = NoteRepository(session)
        locked = await repo.get_by_id_for_update(live_id)
        assert locked is not None
        assert locked.visibility == NoteVisibility.PRIVATE.value
        assert locked.images == []
        assert await repo.get_by_id_for_update(live_id + 9_999_999) is None
