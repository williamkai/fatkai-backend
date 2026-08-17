# tests/use_cases/chat/test_notify_offline_members_use_case.py
"""NotifyOfflineMembersUseCase 單元測試：離線成員過濾（排除在線／被封鎖／發送者本人）。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.chat.repositories import ChatRoomMemberRepository
from app.features.chat.services import ChatRoomService
from app.features.notification.schemas.push_subscription_schema import PushNotificationPayload
from app.features.notification.services import NotificationService
from app.use_cases.chat.notify_offline_members_use_case import NotifyOfflineMembersUseCase


def _member(user_id: int, *, banned: bool = False) -> SimpleNamespace:
    return SimpleNamespace(user_id=user_id, banned_at="2026-01-01" if banned else None)


def _use_case(
    member_repo: AsyncMock | None = None,
    room_service: AsyncMock | None = None,
    notification_service: AsyncMock | None = None,
) -> tuple[NotifyOfflineMembersUseCase, AsyncMock, AsyncMock, AsyncMock]:
    member_repo = member_repo or AsyncMock(spec=ChatRoomMemberRepository)
    room_service = room_service or AsyncMock(spec=ChatRoomService)
    notification_service = notification_service or AsyncMock(spec=NotificationService)
    use_case = NotifyOfflineMembersUseCase(
        member_repo=member_repo, room_service=room_service, notification_service=notification_service
    )
    return use_case, member_repo, room_service, notification_service


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_offline_non_banned_non_sender_member_will_notify_it() -> None:
    use_case, member_repo, room_service, notification_service = _use_case()
    member_repo.list_by_room = AsyncMock(return_value=[_member(1), _member(2)])
    room_service.get_online_user_ids = AsyncMock(return_value=[])

    await use_case.execute(room_id=1, sender_user_id=1, sender_display_name="小明", content="hi")

    notification_service.send_to_users.assert_awaited_once()
    target_user_ids, payload = notification_service.send_to_users.await_args.args
    assert target_user_ids == [2]
    assert isinstance(payload, PushNotificationPayload)
    assert payload.body == "小明：hi"
    assert payload.url == "/chat/1"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_member_is_sender_will_exclude_self() -> None:
    use_case, member_repo, room_service, notification_service = _use_case()
    member_repo.list_by_room = AsyncMock(return_value=[_member(1)])
    room_service.get_online_user_ids = AsyncMock(return_value=[])

    await use_case.execute(room_id=1, sender_user_id=1, sender_display_name="小明", content="hi")

    notification_service.send_to_users.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_member_is_online_will_exclude_it() -> None:
    """已連線成員已即時收到 WS 廣播，不應重複推播。"""
    use_case, member_repo, room_service, notification_service = _use_case()
    member_repo.list_by_room = AsyncMock(return_value=[_member(2)])
    room_service.get_online_user_ids = AsyncMock(return_value=[2])

    await use_case.execute(room_id=1, sender_user_id=1, sender_display_name="小明", content="hi")

    notification_service.send_to_users.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_member_is_banned_will_exclude_it() -> None:
    use_case, member_repo, room_service, notification_service = _use_case()
    member_repo.list_by_room = AsyncMock(return_value=[_member(2, banned=True)])
    room_service.get_online_user_ids = AsyncMock(return_value=[])

    await use_case.execute(room_id=1, sender_user_id=1, sender_display_name="小明", content="hi")

    notification_service.send_to_users.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_long_content_will_truncate_body() -> None:
    use_case, member_repo, room_service, notification_service = _use_case()
    member_repo.list_by_room = AsyncMock(return_value=[_member(2)])
    room_service.get_online_user_ids = AsyncMock(return_value=[])
    long_content = "a" * 200

    await use_case.execute(room_id=1, sender_user_id=1, sender_display_name="小明", content=long_content)

    _target_user_ids, payload = notification_service.send_to_users.await_args.args
    assert payload.body == f"小明：{'a' * 80}…"
