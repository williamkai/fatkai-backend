"""聊天室 REST 端點授權矩陣（deep-code-review 殘餘風險：WS/API 整合層測試缺口）。

聚焦 REST 端點本身（非經 WS `authorize_and_join`）的授權邊界，成員/封鎖狀態透過
`ChatFactory` 直接以 ORM 建立，模擬「已經加入過聊天室」的既有狀態。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from app.core.exceptions import DatabaseError
from app.features.chat.repositories import ChatRoomMemberRepository
from app.shared.constants import ModuleCode
from tests.support.api_client import async_login, auth_headers
from tests.utility.factory import ApiUserFactory, ChatFactory

_BASE = "/v1/chat/rooms"

pytestmark = [
    pytest.mark.transactional,
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.db,
    pytest.mark.redis,
    pytest.mark.asyncio(loop_scope="session"),
]


async def _login_headers(async_client: AsyncClient, api_user_factory: ApiUserFactory) -> tuple[dict[str, str], int]:
    credentials = await api_user_factory.create()
    token = await async_login(async_client, credentials)
    return auth_headers(token), credentials.user_id


# ── 建立聊天室：需要 CHAT 模組權限 ────────────────────────────────────────


async def test_create_room_given_no_chat_module_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """沒有 CHAT 模組權限的一般使用者不可建立聊天室，需先申請或由 admin 開通。"""
    credentials = await api_user_factory.create()
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_BASE, headers=headers, json={"name": "測試房間", "is_public": True})

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_create_room_given_chat_module_will_succeed_and_become_owner(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """持有 CHAT 模組權限的使用者可建立聊天室，建立者即為房主。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.CHAT}))
    headers = auth_headers(await async_login(async_client, credentials))

    response = await async_client.post(_BASE, headers=headers, json={"name": "測試房間", "is_public": True})
    assert response.status_code == 200
    room_id = response.json()["data"]["id"]

    detail = await async_client.get(f"{_BASE}/{room_id}", headers=headers)
    assert detail.json()["data"]["is_owner"] is True


async def test_create_room_given_password_over_bcrypt_limit_will_return_422_and_72_bytes_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
) -> None:
    """R-087／L-061：私人房間密碼超過 bcrypt 的 72 bytes（中文一字約 3 bytes）回 422，剛好 72 bytes 可建立。"""
    credentials = await api_user_factory.create(module_codes=frozenset({ModuleCode.CHAT}))
    headers = auth_headers(await async_login(async_client, credentials))

    too_long = await async_client.post(
        _BASE, headers=headers, json={"name": "長密碼房", "is_public": False, "password": "密" * 25}
    )
    boundary = await async_client.post(
        _BASE, headers=headers, json={"name": "邊界密碼房", "is_public": False, "password": "密" * 24}
    )

    assert too_long.status_code == 422
    assert isinstance(too_long.json()["data"], list)
    assert boundary.status_code == 200


# ── 訊息：封鎖成員的 REST 繞過（M-01 迴歸，前一輪 chat 深度審查記錄的殘餘風險）───────


async def test_update_message_given_banned_member_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """封鎖成員的 REST PATCH /messages/{id} 應得 403，即使訊息是自己發的舊訊息。
    WS 的 authorize_and_join 會擋住封鎖成員連線，但 REST 端點不經過該檢查，
    必須靠 update_message 自己的 _get_active_member_or_raise 擋下（chat 前一輪 M-01）。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    banned_headers, banned_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(
        room_id=room_id, user_id=banned_id, display_name="被封鎖者", banned_at=datetime.now(UTC)
    )
    message_id = await chat_factory.create_message(room_id=room_id, user_id=banned_id, content="hi")

    response = await async_client.patch(
        f"{_BASE}/{room_id}/messages/{message_id}",
        headers=banned_headers,
        json={"content": "應該被拒絕"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_update_message_given_active_member_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """對照組：未被封鎖的一般成員仍可正常編輯自己的訊息，確認上一測試的 403 來自封鎖狀態本身。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    member_headers, member_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=member_id, display_name="成員")
    message_id = await chat_factory.create_message(room_id=room_id, user_id=member_id, content="hi")

    response = await async_client.patch(
        f"{_BASE}/{room_id}/messages/{message_id}",
        headers=member_headers,
        json={"content": "改過的內容"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["content"] == "改過的內容"


async def test_delete_message_given_banned_member_self_delete_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """封鎖成員刪除自己的舊訊息（非房主/admin 代刪）應得 403。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    banned_headers, banned_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(
        room_id=room_id, user_id=banned_id, display_name="被封鎖者", banned_at=datetime.now(UTC)
    )
    message_id = await chat_factory.create_message(room_id=room_id, user_id=banned_id, content="hi")

    response = await async_client.delete(f"{_BASE}/{room_id}/messages/{message_id}", headers=banned_headers)

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_delete_message_given_owner_proxy_delete_of_banned_member_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """房主代刪不受成員封鎖狀態限制（`is_privileged` 分支）。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    _, banned_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(
        room_id=room_id, user_id=banned_id, display_name="被封鎖者", banned_at=datetime.now(UTC)
    )
    message_id = await chat_factory.create_message(room_id=room_id, user_id=banned_id, content="hi")

    response = await async_client.delete(f"{_BASE}/{room_id}/messages/{message_id}", headers=owner_headers)

    assert response.status_code == 200


# ── 房間管理：僅房主可修改/刪除/踢人/解除封鎖 ────────────────────────────────


async def test_update_room_given_non_owner_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    other_headers, _ = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id, name="原名")

    response = await async_client.patch(f"{_BASE}/{room_id}", headers=other_headers, json={"name": "改名"})

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_update_room_given_owner_will_succeed(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id, name="原名")

    response = await async_client.patch(f"{_BASE}/{room_id}", headers=owner_headers, json={"name": "改名"})
    assert response.status_code == 200

    detail = await async_client.get(f"{_BASE}/{room_id}", headers=owner_headers)
    assert detail.json()["data"]["name"] == "改名"


async def test_delete_room_given_non_owner_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    other_headers, _ = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)

    response = await async_client.delete(f"{_BASE}/{room_id}", headers=other_headers)

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_kick_member_given_non_owner_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    other_headers, _ = await _login_headers(async_client, api_user_factory)
    _, target_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=target_id)

    response = await async_client.delete(f"{_BASE}/{room_id}/members/{target_id}", headers=other_headers)

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_kick_member_given_owner_will_ban_target(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    target_headers, target_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=target_id, display_name="被踢者")

    kick_response = await async_client.delete(f"{_BASE}/{room_id}/members/{target_id}", headers=owner_headers)
    assert kick_response.status_code == 200

    members = await async_client.get(f"{_BASE}/{room_id}/members", headers=owner_headers)
    banned = next(m for m in members.json()["data"]["items"] if m["user_id"] == target_id)
    assert banned["is_banned"] is True

    # 已被封鎖成員自己查成員列表（非房主視角）應被拒絕
    self_view = await async_client.get(f"{_BASE}/{room_id}/members", headers=target_headers)
    assert self_view.status_code == 403


async def test_kick_member_given_target_is_owner_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """房主不可被踢，不論是誰打這支 API、target_user_id 為房主一律拒絕。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)

    response = await async_client.delete(f"{_BASE}/{room_id}/members/{owner_id}", headers=owner_headers)

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_unban_member_given_non_owner_will_return_access_denied(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    other_headers, _ = await _login_headers(async_client, api_user_factory)
    _, target_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=target_id, banned_at=datetime.now(UTC))

    response = await async_client.post(f"{_BASE}/{room_id}/members/{target_id}/unban", headers=other_headers)

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_ACCESS_DENIED"


async def test_unban_member_given_owner_will_clear_banned_at(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    _, target_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=target_id, banned_at=datetime.now(UTC))

    response = await async_client.post(f"{_BASE}/{room_id}/members/{target_id}/unban", headers=owner_headers)
    assert response.status_code == 200

    members = await async_client.get(f"{_BASE}/{room_id}/members", headers=owner_headers)
    unbanned = next(m for m in members.json()["data"]["items"] if m["user_id"] == target_id)
    assert unbanned["is_banned"] is False


async def test_list_members_given_many_members_will_paginate_stably_and_hide_banned_from_regular_member(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """L-062：成員清單分頁（穩定排序、跨頁不重複）；一般成員的 Banned 過濾在 query 層，total 不含 Banned。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    member_headers, member_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=owner_id, display_name="房主")
    await chat_factory.add_member(room_id=room_id, user_id=member_id, display_name="一般成員")
    for index in range(3):
        _, other_id = await _login_headers(async_client, api_user_factory)
        await chat_factory.add_member(
            room_id=room_id,
            user_id=other_id,
            display_name=f"封鎖{index}",
            banned_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    page_one = await async_client.get(f"{_BASE}/{room_id}/members?page=1&per_page=2", headers=owner_headers)
    page_two = await async_client.get(f"{_BASE}/{room_id}/members?page=2&per_page=2", headers=owner_headers)
    page_three = await async_client.get(f"{_BASE}/{room_id}/members?page=3&per_page=2", headers=owner_headers)
    regular = await async_client.get(f"{_BASE}/{room_id}/members?per_page=100", headers=member_headers)

    owner_ids = [m["user_id"] for r in (page_one, page_two, page_three) for m in r.json()["data"]["items"]]
    assert page_one.json()["data"]["total"] == 5
    assert len(owner_ids) == len(set(owner_ids)) == 5
    # 房主視角：未封鎖成員排前面
    assert [m["is_banned"] for m in page_one.json()["data"]["items"]] == [False, False]
    assert regular.json()["data"]["total"] == 2
    assert all(not m["is_banned"] for m in regular.json()["data"]["items"])


async def test_list_members_given_per_page_over_limit_will_return_422(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    headers, owner_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)

    response = await async_client.get(f"{_BASE}/{room_id}/members?per_page=101", headers=headers)

    assert response.status_code == 422


async def test_list_messages_given_member_will_page_newest_first_with_cursor_and_redact_deleted_content(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """R-085：歷史訊息由新到舊、before_id 游標翻頁、房間隔離；已刪除訊息保留位置但 content 為 null。"""
    member_headers, member_id = await _login_headers(async_client, api_user_factory)
    _, other_owner_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=other_owner_id)
    other_room_id = await chat_factory.create_room(owner_id=other_owner_id, name="別的房間")
    await chat_factory.add_member(room_id=room_id, user_id=member_id, display_name="我")
    message_ids = [
        await chat_factory.create_message(room_id=room_id, user_id=member_id, content=f"m{i}") for i in range(5)
    ]
    await chat_factory.create_message(room_id=other_room_id, user_id=other_owner_id, content="不該出現")
    deleted = await async_client.delete(f"{_BASE}/{room_id}/messages/{message_ids[3]}", headers=member_headers)
    assert deleted.status_code == 200

    newest = await async_client.get(f"{_BASE}/{room_id}/messages?limit=2", headers=member_headers)
    older = await async_client.get(
        f"{_BASE}/{room_id}/messages?limit=10&before_id={message_ids[3]}", headers=member_headers
    )

    first_page = newest.json()["data"]
    assert [m["id"] for m in first_page] == [message_ids[4], message_ids[3]]
    redacted = first_page[1]
    assert (redacted["is_deleted"], redacted["content"]) == (True, None)
    assert [m["id"] for m in older.json()["data"]] == message_ids[2::-1]
    all_ids = {m["id"] for m in first_page} | {m["id"] for m in older.json()["data"]}
    assert all_ids == set(message_ids)


async def test_list_messages_given_non_member_or_banned_member_will_return_403(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
) -> None:
    """R-085：非成員與已被封鎖的成員都不能讀歷史訊息。"""
    outsider_headers, _ = await _login_headers(async_client, api_user_factory)
    banned_headers, banned_id = await _login_headers(async_client, api_user_factory)
    _, owner_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(
        room_id=room_id, user_id=banned_id, display_name="被封鎖", banned_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    await chat_factory.create_message(room_id=room_id, user_id=owner_id, content="機密")

    outsider = await async_client.get(f"{_BASE}/{room_id}/messages", headers=outsider_headers)
    banned = await async_client.get(f"{_BASE}/{room_id}/messages", headers=banned_headers)
    missing_room = await async_client.get(f"{_BASE}/999999/messages", headers=outsider_headers)

    assert (outsider.status_code, banned.status_code, missing_room.status_code) == (403, 403, 404)


async def test_kick_member_given_failure_after_ban_write_will_roll_back_and_keep_member_active(
    async_client: AsyncClient,
    api_user_factory: ApiUserFactory,
    chat_factory: ChatFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-079：Ban 寫入 flush 後失敗，整筆回滾，成員不會被留下半套的封鎖狀態。"""
    owner_headers, owner_id = await _login_headers(async_client, api_user_factory)
    _, target_id = await _login_headers(async_client, api_user_factory)
    room_id = await chat_factory.create_room(owner_id=owner_id)
    await chat_factory.add_member(room_id=room_id, user_id=target_id, display_name="目標")
    original = ChatRoomMemberRepository.update_instance

    async def flush_then_fail(self: ChatRoomMemberRepository, *args: object, **kwargs: object) -> None:
        await original(self, *args, **kwargs)  # type: ignore[arg-type]
        raise DatabaseError()

    monkeypatch.setattr(ChatRoomMemberRepository, "update_instance", flush_then_fail)
    failed = await async_client.delete(f"{_BASE}/{room_id}/members/{target_id}", headers=owner_headers)
    monkeypatch.undo()

    members = await async_client.get(f"{_BASE}/{room_id}/members", headers=owner_headers)
    target = next(m for m in members.json()["data"]["items"] if m["user_id"] == target_id)
    assert failed.status_code == 500
    assert target["is_banned"] is False
