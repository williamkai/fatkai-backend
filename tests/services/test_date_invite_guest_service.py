# tests/services/test_date_invite_guest_service.py
"""DateInviteGuestService 單元測試：訪客端（免登入，靠 token）狀態機。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import BusinessError, NotFoundError
from app.features.date_invite.repositories import (
    DateInviteGuestRepository,
    DateInviteLocationRepository,
    DateInviteResponseRepository,
)
from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit, GuestRsvpRequest, GuestView
from app.features.date_invite.services.date_invite_guest_service import DateInviteGuestService
from app.shared.constants import DateInviteGuestStatus, DateInviteStatus, DateInviteTimePeriod
from app.utils.date_utils import now_utc, today_tpe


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
        "is_finalized": False,
        "custom_message": None,
        "location": _location_ns(),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _invite_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 1,
        "title": "週末約會",
        "status": DateInviteStatus.OPEN.value,
        "available_start_at": now_utc() - timedelta(hours=1),
        "available_end_at": now_utc() + timedelta(days=10),
        "expires_at": now_utc() + timedelta(days=3),
        "finalized_date": None,
        "finalized_period": None,
        "style": "normal",
        "style_extra": None,
        "locations": [_invite_location_ns()],
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _guest_ns(**overrides: object) -> SimpleNamespace:
    base = {"id": 200, "status": DateInviteGuestStatus.PENDING.value, "invite": _invite_ns(), "response": None}
    base.update(overrides)
    return SimpleNamespace(**base)


def _response_ns(**overrides: object) -> SimpleNamespace:
    base = {"selected_location_id": 100, "selected_time_slots": [], "message": None, "submitted_at": now_utc()}
    base.update(overrides)
    return SimpleNamespace(**base)


def _svc(
    mock_db: AsyncMock,
    guest_repo: AsyncMock | None = None,
    invite_location_repo: AsyncMock | None = None,
    response_repo: AsyncMock | None = None,
) -> DateInviteGuestService:
    return DateInviteGuestService(
        mock_db,
        guest_repo or AsyncMock(spec=DateInviteGuestRepository),
        invite_location_repo or AsyncMock(spec=DateInviteLocationRepository),
        response_repo or AsyncMock(spec=DateInviteResponseRepository),
    )


def _guest_response_submit(**data: object) -> GuestResponseSubmit:
    return GuestResponseSubmit.model_validate(data)


def _guest_rsvp_request(**data: object) -> GuestRsvpRequest:
    return GuestRsvpRequest.model_validate(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_invalid_token_will_raise_not_found(mock_db: AsyncMock) -> None:
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=None)
    svc = _svc(mock_db, guest_repo=guest_repo)

    with pytest.raises(NotFoundError, match="邀請連結無效"):
        await svc.get_view("bad-token")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_open_and_expired_will_return_expired_view(mock_db: AsyncMock) -> None:
    guest = _guest_ns(invite=_invite_ns(expires_at=now_utc() - timedelta(hours=1)))
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    assert result.view == GuestView.EXPIRED
    # 過期後不得洩漏邀請內容
    assert result.title is None
    assert result.locations == []
    assert result.available_start_at is None
    assert result.message is None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_open_and_guest_withdrawn_will_return_withdrawn_view(mock_db: AsyncMock) -> None:
    guest = _guest_ns(status=DateInviteGuestStatus.WITHDRAWN.value)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    assert result.view == GuestView.WITHDRAWN


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_open_and_pending_will_return_form_view(mock_db: AsyncMock) -> None:
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=_guest_ns())
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    assert result.view == GuestView.FORM


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_location_with_private_fields_will_not_expose_note_or_file_id(
    mock_db: AsyncMock,
) -> None:
    location = _location_ns(note="Host 私人備註", image_file_id=99, address="台北市")
    invite = _invite_ns(locations=[_invite_location_ns(location=location)])
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=_guest_ns(invite=invite))
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    dumped = result.model_dump(mode="json")["locations"][0]["location"]
    assert dumped["address"] == "台北市"
    assert "note" not in dumped
    assert "image_file_id" not in dumped


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_finalized_location_snapshot_will_not_expose_note_or_file_id(
    mock_db: AsyncMock,
) -> None:
    snapshot = _location_ns(note="Host 私人備註", image_file_id=99).__dict__
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() + timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
        locations=[_invite_location_ns(is_finalized=True, location_snapshot=snapshot)],
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=_guest_ns(invite=invite))
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    dumped = result.model_dump(mode="json")["finalized_location"]
    assert dumped["name"] == "測試餐廳"
    assert "note" not in dumped
    assert "image_file_id" not in dumped


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_finalized_and_trip_over_will_return_trip_recap_view(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() - timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=_guest_ns(invite=invite))
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    assert result.view == GuestView.TRIP_RECAP


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_finalized_and_guest_confirmed_will_return_finalized_confirmed_view(
    mock_db: AsyncMock,
) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() + timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    guest = _guest_ns(status=DateInviteGuestStatus.CONFIRMED.value, invite=invite)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    assert result.view == GuestView.FINALIZED_CONFIRMED


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_view_given_finalized_and_guest_pending_will_return_finalized_rsvp_view(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() + timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=_guest_ns(invite=invite))
    svc = _svc(mock_db, guest_repo=guest_repo)

    result = await svc.get_view("tok")

    assert result.view == GuestView.FINALIZED_RSVP


@pytest.mark.unit
@pytest.mark.asyncio
async def test_submit_response_given_invite_finalized_will_raise_business_error(mock_db: AsyncMock) -> None:
    guest = _guest_ns(invite=_invite_ns(status=DateInviteStatus.FINALIZED.value))
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    with pytest.raises(BusinessError, match="請改用確認出席功能"):
        await svc.submit_response("tok", _guest_response_submit(attending=False))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_submit_response_given_invite_expired_will_raise_business_error(mock_db: AsyncMock) -> None:
    guest = _guest_ns(invite=_invite_ns(expires_at=now_utc() - timedelta(hours=1)))
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    with pytest.raises(BusinessError, match="邀請已過期"):
        await svc.submit_response("tok", _guest_response_submit(attending=False))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_submit_response_given_not_attending_will_set_withdrawn(mock_db: AsyncMock) -> None:
    guest = _guest_ns()
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    response_repo = AsyncMock(spec=DateInviteResponseRepository)
    svc = _svc(mock_db, guest_repo=guest_repo, response_repo=response_repo)

    await svc.submit_response("tok", _guest_response_submit(attending=False, message="這次不行"))

    response_repo.upsert_for_guest.assert_awaited_once()
    assert response_repo.upsert_for_guest.await_args.args[1]["message"] == "這次不行"
    guest_repo.update_instance.assert_awaited_once_with(guest, {"status": DateInviteGuestStatus.WITHDRAWN.value})
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_submit_response_given_location_not_in_invite_will_raise_not_found(mock_db: AsyncMock) -> None:
    guest = _guest_ns()
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, guest_repo=guest_repo, invite_location_repo=invite_location_repo)

    payload = _guest_response_submit(
        attending=True,
        selected_location_id=999,
        selected_time_slots=[{"date": "2026-01-20", "period": "evening"}],
    )
    with pytest.raises(NotFoundError, match="選擇的地點不屬於此任務"):
        await svc.submit_response("tok", payload)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_submit_response_given_slot_out_of_range_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        available_start_at=datetime(2026, 1, 10, tzinfo=UTC), available_end_at=datetime(2026, 1, 20, tzinfo=UTC)
    )
    guest = _guest_ns(invite=invite)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=_invite_location_ns())
    svc = _svc(mock_db, guest_repo=guest_repo, invite_location_repo=invite_location_repo)

    payload = _guest_response_submit(
        attending=True,
        selected_location_id=100,
        selected_time_slots=[{"date": "2026-02-01", "period": "evening"}],
    )
    with pytest.raises(BusinessError, match="不在可赴約區間內"):
        await svc.submit_response("tok", payload)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_submit_response_given_valid_attending_will_upsert_and_set_responded(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        available_start_at=datetime(2026, 1, 10, tzinfo=UTC), available_end_at=datetime(2026, 1, 20, tzinfo=UTC)
    )
    guest = _guest_ns(invite=invite)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    invite_location_repo.get_by_invite_and_id = AsyncMock(return_value=_invite_location_ns())
    response_repo = AsyncMock(spec=DateInviteResponseRepository)
    svc = _svc(mock_db, guest_repo=guest_repo, invite_location_repo=invite_location_repo, response_repo=response_repo)

    payload = _guest_response_submit(
        attending=True,
        selected_location_id=100,
        selected_time_slots=[{"date": "2026-01-15", "period": "evening"}],
        message="期待！",
    )
    await svc.submit_response("tok", payload)

    upsert_data = response_repo.upsert_for_guest.await_args.args[1]
    assert upsert_data["selected_location_id"] == 100
    assert upsert_data["selected_time_slots"] == [{"date": "2026-01-15", "period": "evening"}]
    guest_repo.update_instance.assert_awaited_once_with(guest, {"status": DateInviteGuestStatus.RESPONDED.value})
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rsvp_given_invite_not_finalized_will_raise_business_error(mock_db: AsyncMock) -> None:
    guest = _guest_ns()
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    with pytest.raises(BusinessError, match="尚未定案"):
        await svc.rsvp("tok", _guest_rsvp_request(attending=True))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rsvp_given_trip_already_over_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() - timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    guest = _guest_ns(invite=invite)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    with pytest.raises(BusinessError, match="活動已結束"):
        await svc.rsvp("tok", _guest_rsvp_request(attending=True))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rsvp_given_attending_true_will_set_confirmed(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() + timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    guest = _guest_ns(invite=invite)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    await svc.rsvp("tok", _guest_rsvp_request(attending=True))

    guest_repo.update_instance.assert_awaited_once_with(guest, {"status": DateInviteGuestStatus.CONFIRMED.value})
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rsvp_given_attending_false_will_set_withdrawn(mock_db: AsyncMock) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() + timedelta(days=1),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    guest = _guest_ns(invite=invite, status=DateInviteGuestStatus.CONFIRMED.value)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    guest_repo.get_by_token = AsyncMock(return_value=guest)
    svc = _svc(mock_db, guest_repo=guest_repo)

    await svc.rsvp("tok", _guest_rsvp_request(attending=False))

    guest_repo.update_instance.assert_awaited_once_with(guest, {"status": DateInviteGuestStatus.WITHDRAWN.value})


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("days_after", [30, 31])
async def test_get_view_given_finalized_guest_access_boundary_will_recap_or_reject(
    mock_db: AsyncMock,
    days_after: int,
) -> None:
    invite = _invite_ns(
        status=DateInviteStatus.FINALIZED.value,
        finalized_date=today_tpe() - timedelta(days=days_after),
        finalized_period=DateInviteTimePeriod.EVENING.value,
    )
    repo = AsyncMock(spec=DateInviteGuestRepository)
    repo.get_by_token.return_value = _guest_ns(invite=invite)
    service = _svc(mock_db, guest_repo=repo)

    if days_after == 30:
        assert (await service.get_view("tok")).view == GuestView.TRIP_RECAP
    else:
        with pytest.raises(NotFoundError, match="邀請連結無效"):
            await service.get_view("tok")


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["response", "rsvp"])
async def test_guest_write_given_finalized_token_older_than_30_days_will_reject_without_commit(
    mock_db: AsyncMock,
    operation: str,
) -> None:
    repo = AsyncMock(spec=DateInviteGuestRepository)
    repo.get_by_token.return_value = _guest_ns(
        invite=_invite_ns(
            status=DateInviteStatus.FINALIZED.value,
            finalized_date=today_tpe() - timedelta(days=31),
        )
    )
    service = _svc(mock_db, guest_repo=repo)

    with pytest.raises(NotFoundError, match="邀請連結無效"):
        if operation == "response":
            await service.submit_response("tok", _guest_response_submit(attending=False))
        else:
            await service.rsvp("tok", _guest_rsvp_request(attending=True))

    repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()
