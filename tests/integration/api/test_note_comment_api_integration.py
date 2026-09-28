"""Note Comment HTTP API：父 Note 公開狀態、留言寫入／查詢邊界與留言串生命週期（H-001、L-052、L-053、R-076）。"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.core.config import settings
from app.shared.constants import ModuleCode, NoteVisibility
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, NoteFactory

_NOTES = f"{settings.API_V1_STR}/notes"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_comment_given_note_made_private_will_reject_patch_and_hide_mine_ids(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    """H-001：Note 轉私人後留言 PATCH 回 404、內容不變；L-052：Mine 回空陣列。"""
    author = await api_user_factory.create(module_codes=frozenset({ModuleCode.NOTE}))
    author_headers = auth_headers(await async_login(async_client, author))
    commenter = await api_user_factory.create(nickname="留言者")
    commenter_headers = auth_headers(await async_login(async_client, commenter))
    note_id = await note_factory.create(
        user_id=author.user_id, title="將轉私人", content="內容", tags=[], visibility=NoteVisibility.PUBLIC
    )
    created = _success_data(
        await async_client.post(f"{_NOTES}/{note_id}/comments", headers=commenter_headers, json={"content": "原留言"})
    )
    mine_before = await async_client.get(f"{_NOTES}/{note_id}/comments/mine", headers=commenter_headers)

    made_private = await async_client.patch(
        f"{_NOTES}/{note_id}", headers=author_headers, json={"visibility": "private"}
    )
    patched = await async_client.patch(
        f"{_NOTES}/{note_id}/comments/{created['id']}", headers=commenter_headers, json={"content": "私人後修改"}
    )
    mine_after = await async_client.get(f"{_NOTES}/{note_id}/comments/mine", headers=commenter_headers)

    assert created["author_nickname"] == "留言者" and created["content"] == "原留言"
    assert mine_before.json()["data"] == [created["id"]]
    assert made_private.status_code == 200
    assert patched.status_code == 404
    assert mine_after.json()["data"] == []


async def test_comment_given_public_note_will_update_and_return_author_identity(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    """L-053：作者資訊在 commit 前組好，建立與修改的回應都帶正確的暱稱與內容。"""
    author = await api_user_factory.create()
    commenter = await api_user_factory.create(nickname="修改者")
    headers = auth_headers(await async_login(async_client, commenter))
    note_id = await note_factory.create(
        user_id=author.user_id, title="公開文", content="內容", tags=[], visibility=NoteVisibility.PUBLIC
    )
    created = _success_data(
        await async_client.post(f"{_NOTES}/{note_id}/comments", headers=headers, json={"content": "第一版"})
    )

    updated = _success_data(
        await async_client.patch(
            f"{_NOTES}/{note_id}/comments/{created['id']}", headers=headers, json={"content": "第二版"}
        )
    )

    assert (updated["id"], updated["author_nickname"], updated["content"]) == (created["id"], "修改者", "第二版")


async def test_comment_thread_given_top_level_deleted_will_keep_position_and_replies_and_reject_new_reply(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    note_factory: NoteFactory,
) -> None:
    """R-076：刪除頂層留言後仍留在原位置、內容為 null、保留回覆；匿名回覆遮蔽作者；已刪留言不能再被回覆。"""
    author = await api_user_factory.create()
    first_headers = auth_headers(await async_login(async_client, await api_user_factory.create(nickname="甲")))
    second_headers = auth_headers(await async_login(async_client, await api_user_factory.create(nickname="乙")))
    note_id = await note_factory.create(
        user_id=author.user_id, title="留言串", content="內容", tags=[], visibility=NoteVisibility.PUBLIC
    )
    comments = f"{_NOTES}/{note_id}/comments"
    top = _success_data(await async_client.post(comments, headers=first_headers, json={"content": "頂層一"}))
    reply = _success_data(
        await async_client.post(
            comments,
            headers=second_headers,
            json={"content": "匿名回覆", "parent_comment_id": top["id"], "is_anonymous": True},
        )
    )
    later = _success_data(await async_client.post(comments, headers=second_headers, json={"content": "頂層二"}))

    assert (await async_client.delete(f"{comments}/{top['id']}", headers=first_headers)).status_code == 200
    threads = _success_data(await async_client.get(comments))["items"]
    rejected = await async_client.post(
        comments, headers=second_headers, json={"content": "回覆已刪", "parent_comment_id": top["id"]}
    )

    assert [thread["comment"]["id"] for thread in threads] == [top["id"], later["id"]]
    deleted = threads[0]["comment"]
    assert (deleted["is_deleted"], deleted["content"]) == (True, None)
    [kept_reply] = threads[0]["replies"]
    assert (kept_reply["id"], kept_reply["content"]) == (reply["id"], "匿名回覆")
    assert (kept_reply["author_nickname"], kept_reply["author_uuid"]) == (None, None)
    assert rejected.status_code == 404


def _success_data(response: Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert isinstance(data, dict)
    return data
