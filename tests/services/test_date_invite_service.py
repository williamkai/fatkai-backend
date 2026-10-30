# tests/services/test_date_invite_service.py
"""DateInviteService 單元測試：host 端任務／候選地點／受邀者 CRUD 與 owner-scope 規則。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import BusinessError, NotFoundError
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteRepository,
    DateInviteResponseRepository,
    DateLocationRepository,
)
from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit
from app.features.date_invite.schemas.guest_schema import GuestCreate
from app.features.date_invite.schemas.invite_schema import (
    InviteCreate,
    InviteLocationInput,
    InviteLocationsBatchUpdate,
    InviteUpdate,
)
from app.features.date_invite.services.date_invite_guest_service import DateInviteGuestService
from app.features.date_invite.services.date_invite_service import DateInviteService
from app.shared.constants import DateInviteGuestStatus, DateInviteStatus
from app.utils.date_utils import to_tpe_calendar_date

_BASE_DT = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def _dt(offset_hours: int = 0) -> datetime:
    return _BASE_DT + timedelta(hours=offset_hours)


def _future(offset_hours: int) -> datetime:
    return datetime.now(UTC) + timedelta(hours=offset_hours)


def _location_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 1,
        "name": "測試餐廳",
        "address": None,
        "note": None,
        "image_url": None,
        "image_file_id": None,
        "map_url": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _invite_location_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 100,
        "invite_id": 1,
        "location_id": 1,
        "sort_order": 0,
        "is_finalized": False,
        "custom_message": None,
        "location": _location_ns(),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _guest_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 200,
        "invite_id": 1,
        "token": "tok-abc",
        "guest_label": None,
        "status": "pending",
        "created_at": _dt(),
        "response": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _invite_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 1,
        "host_user_id": 1,
        "title": "週末約會",
        "status": DateInviteStatus.OPEN.value,
        "available_start_at": _dt(),
        "available_end_at": _dt(48),
        "expires_at": _dt(96),
        "finalized_date": None,
        "finalized_period": None,
        "style": "normal",
        "style_extra": None,
        "locations": [_invite_location_ns()],
        "guests": [],
        "created_at": _dt(),
        "updated_at": _dt(),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _svc(
    mock_db: AsyncMock,
    invite_repo: AsyncMock | None = None,
    invite_location_repo: AsyncMock | None = None,
    location_repo: AsyncMock | None = None,
    guest_repo: AsyncMock | None = None,
    response_repo: AsyncMock | None = None,
) -> DateInviteService:
    return DateInviteService(
        mock_db,
        invite_repo or AsyncMock(spec=DateInviteRepository),
        invite_location_repo or AsyncMock(spec=DateInviteLocationRepository),
        location_repo or AsyncMock(spec=DateLocationRepository),
        guest_repo or AsyncMock(spec=DateInviteGuestRepository),
        response_repo or AsyncMock(spec=DateInviteResponseRepository),
    )


def _invite_create(**data: object) -> InviteCreate:
    return InviteCreate.model_validate(data)


def _invite_update(**data: object) -> InviteUpdate:
    return InviteUpdate.model_validate(data)


def _invite_location_input(**data: object) -> InviteLocationInput:
    return InviteLocationInput.model_validate(data)


def _guest_create(**data: object) -> GuestCreate:
    return GuestCreate.model_validate(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_invite_given_location_not_owned_by_host_will_raise_not_found(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.list_ids_by_host_and_ids = AsyncMock(return_value=set())
    invite_repo = AsyncMock(spec=DateInviteRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, location_repo=location_repo)

    obj_in = _invite_create(
        title="週末約會",
        available_start_at=_future(0),
        available_end_at=_future(48),
        expires_at=_future(96),
        locations=[{"location_id": 99}],
    )

    with pytest.raises(NotFoundError, match="找不到地點"):
        await svc.create_invite(host_user_id=1, obj_in=obj_in)

    invite_repo.create.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_invite_given_valid_locations_will_create_with_sort_order(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.list_ids_by_host_and_ids = AsyncMock(return_value={1, 2})
    created = _invite_ns(id=5)
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.create = AsyncMock(return_value=created)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=created)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo, location_repo=location_repo)

    obj_in = _invite_create(
        title="週末約會",
        available_start_at=_future(0),
        available_end_at=_future(48),
        expires_at=_future(96),
        locations=[
            {"location_id": 1, "custom_message": "第一選擇"},
            {"location_id": 2},
        ],
    )

    result = await svc.create_invite(host_user_id=1, obj_in=obj_in)

    location_repo.list_ids_by_host_and_ids.assert_awaited_once_with(1, [1, 2])
    location_repo.get_by_host_and_id.assert_not_awaited()
    assert invite_location_repo.create.await_count == 2
    second_call_data = invite_location_repo.create.await_args_list[1].args[0]
    assert second_call_data["sort_order"] == 1
    assert result.id == 5
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_given_not_open_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value)
    )
    svc = _svc(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="已定案，無法再修改"):
        await svc.update_invite(host_user_id=1, invite_id=1, obj_in=_invite_update(title="新標題"))

    invite_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_given_open_will_update_and_commit(mock_db: AsyncMock) -> None:
    invite = _invite_ns()
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    svc = _svc(mock_db, invite_repo=invite_repo)

    await svc.update_invite(host_user_id=1, invite_id=1, obj_in=_invite_update(title="新標題"))

    invite_repo.update_instance.assert_awaited_once_with(invite, {"title": "新標題"})
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_missing_invite_location_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    obj_in = InviteLocationsBatchUpdate.model_validate(
        {"locations": [{"invite_location_id": 999, "custom_message": "改文案"}]}
    )
    with pytest.raises(NotFoundError, match="找不到此任務底下的候選地點"):
        await svc.update_invite_locations(host_user_id=1, invite_id=1, obj_in=obj_in)

    invite_location_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_order_mismatch_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    obj_in = InviteLocationsBatchUpdate.model_validate({"order": [100, 101]})
    with pytest.raises(BusinessError, match="須為此任務底下全部候選地點ID的排列"):
        await svc.update_invite_locations(host_user_id=1, invite_id=1, obj_in=obj_in)

    invite_location_repo.reorder.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_valid_will_update_message_and_reorder(mock_db: AsyncMock) -> None:
    invite_location = _invite_location_ns(id=100)
    invite = _invite_ns(locations=[invite_location])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    obj_in = InviteLocationsBatchUpdate.model_validate(
        {"locations": [{"invite_location_id": 100, "custom_message": "改文案"}], "order": [100]}
    )
    await svc.update_invite_locations(host_user_id=1, invite_id=1, obj_in=obj_in)

    invite_location_repo.update_instance.assert_awaited_once_with(invite_location, {"custom_message": "改文案"})
    invite_location_repo.reorder.assert_awaited_once_with(1, [100])
    invite_location_repo.get_by_invite_and_id.assert_not_awaited()
    invite_location_repo.list_by_invite.assert_not_awaited()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_foreign_id_mixed_in_will_not_start_any_write(mock_db: AsyncMock) -> None:
    """混入外任務 id 時，驗證階段即失敗，前面合法的項目也不會被寫入。"""
    invite = _invite_ns(locations=[_invite_location_ns(id=100), _invite_location_ns(id=101)])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    obj_in = InviteLocationsBatchUpdate.model_validate(
        {
            "locations": [
                {"invite_location_id": 100, "custom_message": "合法"},
                {"invite_location_id": 999, "custom_message": "外任務"},
            ]
        }
    )
    with pytest.raises(NotFoundError, match="id=999"):
        await svc.update_invite_locations(host_user_id=1, invite_id=1, obj_in=obj_in)

    invite_location_repo.update_instance.assert_not_awaited()
    invite_location_repo.reorder.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_valid_locations_but_bad_order_will_not_write_messages(
    mock_db: AsyncMock,
) -> None:
    invite = _invite_ns(locations=[_invite_location_ns(id=100), _invite_location_ns(id=101)])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    obj_in = InviteLocationsBatchUpdate.model_validate(
        {"locations": [{"invite_location_id": 100, "custom_message": "文案"}], "order": [100]}
    )
    with pytest.raises(BusinessError, match="order"):
        await svc.update_invite_locations(host_user_id=1, invite_id=1, obj_in=obj_in)

    invite_location_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_order_only_will_reorder_without_message_updates(
    mock_db: AsyncMock,
) -> None:
    invite = _invite_ns(locations=[_invite_location_ns(id=100), _invite_location_ns(id=101)])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    await svc.update_invite_locations(
        host_user_id=1, invite_id=1, obj_in=InviteLocationsBatchUpdate.model_validate({"order": [101, 100]})
    )

    invite_location_repo.update_instance.assert_not_awaited()
    invite_location_repo.reorder.assert_awaited_once_with(1, [101, 100])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_locations_given_duplicate_id_will_apply_in_input_order_last_write_wins(
    mock_db: AsyncMock,
) -> None:
    target = _invite_location_ns(id=100)
    invite = _invite_ns(locations=[target])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    obj_in = InviteLocationsBatchUpdate.model_validate(
        {
            "locations": [
                {"invite_location_id": 100, "custom_message": "第一次"},
                {"invite_location_id": 100, "custom_message": "最後一次"},
            ]
        }
    )
    await svc.update_invite_locations(host_user_id=1, invite_id=1, obj_in=obj_in)

    messages = [call.args[1]["custom_message"] for call in invite_location_repo.update_instance.await_args_list]
    assert messages == ["第一次", "最後一次"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_invite_location_given_not_open_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value)
    )
    svc = _svc(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="已定案，無法再新增候選地點"):
        await svc.add_invite_location(host_user_id=1, invite_id=1, obj_in=_invite_location_input(location_id=2))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_invite_location_given_location_not_owned_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, invite_repo=invite_repo, location_repo=location_repo)

    with pytest.raises(NotFoundError, match="找不到地點"):
        await svc.add_invite_location(host_user_id=1, invite_id=1, obj_in=_invite_location_input(location_id=99))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_invite_location_given_duplicate_location_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=_location_ns(id=1))
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.list_by_invite = AsyncMock(return_value=[_invite_location_ns(location_id=1)])
    svc = _svc(mock_db, invite_repo=invite_repo, location_repo=location_repo, invite_location_repo=invite_location_repo)

    with pytest.raises(BusinessError, match="此地點已經是候選地點之一"):
        await svc.add_invite_location(host_user_id=1, invite_id=1, obj_in=_invite_location_input(location_id=1))

    invite_location_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_invite_location_given_twenty_candidates_will_reject_before_write(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update.return_value = _invite_ns()
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id.return_value = _location_ns(id=21)
    links = AsyncMock(spec=DateInviteLocationRepository)
    links.list_by_invite.return_value = [_invite_location_ns(location_id=i) for i in range(1, 21)]
    service = _svc(mock_db, invite_repo=invite_repo, location_repo=location_repo, invite_location_repo=links)

    with pytest.raises(BusinessError, match="候選地點最多 20 個"):
        await service.add_invite_location(1, 1, _invite_location_input(location_id=21))

    links.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_invite_location_given_valid_will_create_and_expire_session(mock_db: AsyncMock) -> None:
    invite = _invite_ns()
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=_location_ns(id=2))
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.list_by_invite = AsyncMock(return_value=[_invite_location_ns(location_id=1)])
    svc = _svc(mock_db, invite_repo=invite_repo, location_repo=location_repo, invite_location_repo=invite_location_repo)

    await svc.add_invite_location(host_user_id=1, invite_id=1, obj_in=_invite_location_input(location_id=2))

    create_data = invite_location_repo.create.await_args.args[0]
    assert create_data == {"invite_id": 1, "location_id": 2, "custom_message": None, "sort_order": 1}
    mock_db.expire_all.assert_called_once()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_invite_location_given_gap_in_sort_order_will_use_max_plus_one(mock_db: AsyncMock) -> None:
    # 原為 0、1、2，移除中間筆後剩 0、2；新筆不得與既有最大值 2 重複
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=_location_ns(id=9))
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.list_by_invite = AsyncMock(
        return_value=[
            _invite_location_ns(id=100, location_id=1, sort_order=0),
            _invite_location_ns(id=102, location_id=3, sort_order=2),
        ]
    )
    svc = _svc(mock_db, invite_repo=invite_repo, location_repo=location_repo, invite_location_repo=invite_location_repo)

    await svc.add_invite_location(host_user_id=1, invite_id=1, obj_in=_invite_location_input(location_id=9))

    assert invite_location_repo.create.await_args.args[0]["sort_order"] == 3


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_not_open_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value)
    )
    svc = _svc(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="已定案，無法再移除候選地點"):
        await svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=100)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_missing_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    with pytest.raises(NotFoundError, match="找不到此任務底下的候選地點"):
        await svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=999)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_only_one_remaining_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    invite_location = _invite_location_ns(id=100)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=invite_location)
    invite_location_repo.list_by_invite = AsyncMock(return_value=[invite_location])
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo)

    with pytest.raises(BusinessError, match="任務至少需保留一筆候選地點"):
        await svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=100)

    invite_location_repo.delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_guest_selected_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    invite_location = _invite_location_ns(id=100)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=invite_location)
    invite_location_repo.list_by_invite = AsyncMock(return_value=[invite_location, _invite_location_ns(id=101)])
    response_repo = AsyncMock(spec=DateInviteResponseRepository)
    response_repo.exists_by_selected_location = AsyncMock(return_value=True)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo, response_repo=response_repo)

    with pytest.raises(BusinessError, match="已有訪客選擇此地點"):
        await svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=100)

    invite_location_repo.delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_guest_check_will_lock_parent_invite_before_checking(
    mock_db: AsyncMock,
) -> None:
    """先取得父邀請列鎖（與訪客提交同一把鎖）才檢查「是否已有訪客選擇」，避免檢查後被訪客提交交錯。"""
    events: list[str] = []
    invite = _invite_ns()
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = AsyncMock(return_value=invite)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(side_effect=lambda *_: events.append("lock") or invite)
    invite_location = _invite_location_ns(id=100)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=invite_location)
    invite_location_repo.list_by_invite = AsyncMock(return_value=[invite_location, _invite_location_ns(id=101)])
    response_repo = AsyncMock(spec=DateInviteResponseRepository)
    response_repo.exists_by_selected_location = AsyncMock(side_effect=lambda *_: events.append("check") or False)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo, response_repo=response_repo)

    await svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=100)

    assert events[:2] == ["lock", "check"]
    invite_repo.get_by_host_and_id_for_update.assert_awaited_once_with(1, 1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_valid_will_delete_and_commit(mock_db: AsyncMock) -> None:
    invite = _invite_ns()
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_location = _invite_location_ns(id=100)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=invite_location)
    invite_location_repo.list_by_invite = AsyncMock(return_value=[invite_location, _invite_location_ns(id=101)])
    response_repo = AsyncMock(spec=DateInviteResponseRepository)
    response_repo.exists_by_selected_location = AsyncMock(return_value=False)
    svc = _svc(mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo, response_repo=response_repo)

    await svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=100)

    invite_location_repo.delete.assert_awaited_once_with(100)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_invite_location_given_guest_withdrew_after_attending_will_succeed(mock_db: AsyncMock) -> None:
    """回歸測試：訪客先 attending=True 選定候選地點 A，之後同一 token 改送
    attending=False 撤回；DateInviteGuestService.submit_response 的撤回分支須一併清空
    selected_location_id／selected_time_slots，否則 DateInviteService.remove_invite_location
    的 exists_by_selected_location 會誤判「仍有訪客選擇」而永久擋下地點 A 的移除。
    """
    invite = _invite_ns(
        expires_at=datetime(2099, 1, 1, tzinfo=UTC),
        locations=[_invite_location_ns(id=100), _invite_location_ns(id=101, location_id=2)],
    )
    guest = _guest_ns(invite=invite)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=_invite_location_ns(id=100))
    invite_location_repo.list_by_invite = AsyncMock(
        return_value=[_invite_location_ns(id=100), _invite_location_ns(id=101, location_id=2)]
    )

    # 假 response_repo：用一個共用的 dict 模擬 DB 列狀態，upsert 寫入、exists_by_selected_location
    # 依目前狀態查詢，才能如實重現「撤回是否真的清空欄位」這個跨 service 的因果關係。
    stored: dict[str, object] = {}

    async def _upsert_for_guest(_guest_id: int, data: dict[str, object]) -> SimpleNamespace:
        stored.update(data)
        return SimpleNamespace(**stored)

    async def _exists_by_selected_location(invite_location_id: int) -> bool:
        return stored.get("selected_location_id") == invite_location_id

    response_repo = AsyncMock(spec=DateInviteResponseRepository)
    response_repo.upsert_for_guest = AsyncMock(side_effect=_upsert_for_guest)
    response_repo.exists_by_selected_location = AsyncMock(side_effect=_exists_by_selected_location)

    guest_svc = DateInviteGuestService(mock_db, guest_repo, invite_location_repo, response_repo)

    # Step 1：訪客 attending=True，選定候選地點 A（invite_location_id=100）
    attend_payload = GuestResponseSubmit.model_validate(
        {
            "attending": True,
            "selected_location_id": 100,
            "selected_time_slots": [{"date": "2026-01-15", "period": "evening"}],
        }
    )
    await guest_svc.submit_response("tok", attend_payload)
    assert stored["selected_location_id"] == 100

    # Step 2：同一 token 改送 attending=False 撤回
    withdraw_payload = GuestResponseSubmit.model_validate({"attending": False, "message": "臨時有事"})
    await guest_svc.submit_response("tok", withdraw_payload)
    assert stored["selected_location_id"] is None
    assert stored["selected_time_slots"] is None

    # Step 3：host 呼叫 remove_invite_location 移除地點 A，應不再被誤擋
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    host_svc = _svc(
        mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo, response_repo=response_repo
    )
    mock_db.commit.reset_mock()

    await host_svc.remove_invite_location(host_user_id=1, invite_id=1, invite_location_id=100)

    invite_location_repo.delete.assert_awaited_once_with(100)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_invite_given_not_owned_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update.return_value = None
    svc = _svc(mock_db, invite_repo=invite_repo)

    with pytest.raises(NotFoundError, match="找不到該約會邀請任務"):
        await svc.delete_invite(host_user_id=1, invite_id=1)

    invite_repo.soft_delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_invite_given_owned_will_soft_delete_and_commit(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update.return_value = _invite_ns(id=7)
    svc = _svc(mock_db, invite_repo=invite_repo)

    result = await svc.delete_invite(host_user_id=1, invite_id=7)

    assert result is True
    invite_repo.soft_delete.assert_awaited_once_with(7)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_guest_given_invite_not_owned_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=None)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    svc = _svc(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    with pytest.raises(NotFoundError, match="找不到該約會邀請任務"):
        await svc.add_guest(host_user_id=1, invite_id=1, obj_in=_guest_create(guest_label="小明"))

    guest_repo.create.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_add_guest_given_valid_will_create_guest_with_token(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.create = AsyncMock(return_value=_guest_ns(guest_label="小明"))
    svc = _svc(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    result = await svc.add_guest(host_user_id=1, invite_id=1, obj_in=_guest_create(guest_label="小明"))

    create_data = guest_repo.create.await_args.args[0]
    assert create_data["invite_id"] == 1
    assert create_data["guest_label"] == "小明"
    assert isinstance(create_data["token"], str) and len(create_data["token"]) > 0
    assert result.guest_label == "小明"
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_guest_given_not_found_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_invite_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    with pytest.raises(NotFoundError, match="找不到該受邀者"):
        await svc.remove_guest(host_user_id=1, invite_id=1, guest_id=999)

    guest_repo.delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_guest_given_valid_will_delete_and_commit(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_invite_and_id = AsyncMock(return_value=_guest_ns(id=200))
    svc = _svc(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    result = await svc.remove_guest(host_user_id=1, invite_id=1, guest_id=200)

    assert result is True
    guest_repo.delete.assert_awaited_once_with(200)
    mock_db.commit.assert_awaited_once()


def _responded_guest(slot_hours_ahead: int) -> SimpleNamespace:
    slot_date = to_tpe_calendar_date(_future(slot_hours_ahead)).isoformat()
    return _guest_ns(
        status=DateInviteGuestStatus.RESPONDED.value,
        response=SimpleNamespace(
            selected_location_id=100,
            selected_time_slots=[{"date": slot_date, "period": "evening"}],
            message=None,
            submitted_at=_dt(),
        ),
    )


def _open_invite_with_guest(guest: SimpleNamespace) -> SimpleNamespace:
    return _invite_ns(available_start_at=_future(1), available_end_at=_future(96), guests=[guest])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_given_shrunk_window_excludes_existing_response_will_raise_business_error(
    mock_db: AsyncMock,
) -> None:
    """縮小可赴約區間後，已有訪客回覆的時段落在新區間外時拒絕，避免留下矛盾的歷史回覆。"""
    invite = _open_invite_with_guest(_responded_guest(slot_hours_ahead=90))
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    svc = _svc(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="已有訪客回覆"):
        await svc.update_invite(1, 1, _invite_update(available_end_at=_future(30)))

    invite_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_given_shrunk_window_still_contains_responses_will_update(mock_db: AsyncMock) -> None:
    invite = _open_invite_with_guest(_responded_guest(slot_hours_ahead=26))
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    svc = _svc(mock_db, invite_repo=invite_repo)

    await svc.update_invite(1, 1, _invite_update(available_end_at=_future(50)))

    invite_repo.update_instance.assert_awaited_once()
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_invite_given_window_end_in_past_will_raise_business_error(mock_db: AsyncMock) -> None:
    """可赴約區間必須還有未來的部分，更新時也一樣。"""
    invite = _invite_ns(available_start_at=_future(-48), available_end_at=_future(96))
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    svc = _svc(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="不可早於現在"):
        await svc.update_invite(1, 1, _invite_update(available_end_at=_future(-1)))

    invite_repo.update_instance.assert_not_awaited()


@pytest.mark.parametrize("status", [DateInviteGuestStatus.RESPONDED.value, DateInviteGuestStatus.CONFIRMED.value])
@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_guest_given_finalized_invite_and_replied_guest_will_raise_business_error(
    mock_db: AsyncMock, status: str
) -> None:
    """定案後不可移除已回覆／已確認的受邀者（移除會連回覆一起 cascade 刪除）。"""
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value)
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_invite_and_id = AsyncMock(return_value=_guest_ns(id=200, status=status))
    svc = _svc(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    with pytest.raises(BusinessError, match="定案後"):
        await svc.remove_guest(1, 1, 200)

    guest_repo.delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_remove_guest_given_finalized_invite_and_pending_guest_will_delete(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id = invite_repo.get_by_host_and_id_for_update = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value)
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_invite_and_id = AsyncMock(return_value=_guest_ns(id=200, status="pending"))
    svc = _svc(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    assert await svc.remove_guest(1, 1, 200) is True
    guest_repo.delete.assert_awaited_once_with(200)
