# tests/services/test_finalize_date_invite_use_case.py
"""FinalizeDateInviteUseCase 單元測試：跨 DateInvite／DateInviteLocation／DateInviteGuest 三張表定案協調。"""

from datetime import UTC, datetime, time, timedelta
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
from app.features.date_invite.schemas.finalize_schema import FinalizeRequest
from app.features.date_invite.services import DateInviteService
from app.features.date_invite.use_cases.finalize_date_invite_use_case import FinalizeDateInviteUseCase
from app.shared.constants import DateInviteGuestStatus, DateInviteStatus, DateInviteTimePeriod
from app.utils.date_utils import TPE_TZ, today_tpe

# 定案日不可早於今天，故測試日期一律相對 today_tpe() 計算
_TODAY = today_tpe()
_FINAL_DATE = _TODAY + timedelta(days=10)
_RANGE_START = datetime.combine(_TODAY - timedelta(days=5), time.min, tzinfo=TPE_TZ)
_RANGE_END = datetime.combine(_TODAY + timedelta(days=20), time.min, tzinfo=TPE_TZ)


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


def _response_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "selected_location_id": 100,
        "selected_time_slots": [{"date": _FINAL_DATE.isoformat(), "period": "evening"}],
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _guest_ns(**overrides: object) -> SimpleNamespace:
    base = {"id": 200, "status": DateInviteGuestStatus.RESPONDED.value, "response": _response_ns()}
    base.update(overrides)
    return SimpleNamespace(**base)


def _invite_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 1,
        "host_user_id": 1,
        "title": "週末約會",
        "status": DateInviteStatus.OPEN.value,
        "available_start_at": _RANGE_START,
        "available_end_at": _RANGE_END,
        "expires_at": datetime(2026, 2, 1, tzinfo=UTC),
        "finalized_date": None,
        "finalized_period": None,
        "style": "normal",
        "style_extra": None,
        "locations": [_invite_location_ns()],
        "guests": [_guest_ns()],
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "updated_at": datetime(2026, 1, 1, tzinfo=UTC),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _use_case(
    mock_db: AsyncMock,
    invite_repo: AsyncMock | None = None,
    invite_location_repo: AsyncMock | None = None,
    guest_repo: AsyncMock | None = None,
) -> FinalizeDateInviteUseCase:
    invite_service = DateInviteService(
        mock_db,
        invite_repo or AsyncMock(spec=DateInviteRepository),
        invite_location_repo or AsyncMock(spec=DateInviteLocationRepository),
        AsyncMock(spec=DateLocationRepository),
        guest_repo or AsyncMock(spec=DateInviteGuestRepository),
        AsyncMock(spec=DateInviteResponseRepository),
    )
    return FinalizeDateInviteUseCase(mock_db, invite_service)


def _request(**overrides: object) -> FinalizeRequest:
    base = {"location_id": 100, "finalized_date": _FINAL_DATE, "finalized_period": DateInviteTimePeriod.EVENING}
    base.update(overrides)
    return FinalizeRequest.model_validate(base)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_invite_not_owned_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, invite_repo=invite_repo)

    with pytest.raises(NotFoundError, match="找不到該約會邀請任務"):
        await use_case.execute(host_user_id=1, invite_id=1, payload=_request())

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_already_finalized_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value)
    )
    use_case = _use_case(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="此任務已定案"):
        await use_case.execute(host_user_id=1, invite_id=1, payload=_request())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_location_not_in_invite_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    use_case = _use_case(mock_db, invite_repo=invite_repo)

    with pytest.raises(NotFoundError, match="選擇的地點不屬於此任務"):
        await use_case.execute(host_user_id=1, invite_id=1, payload=_request(location_id=999))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_date_out_of_range_will_raise_business_error(mock_db: AsyncMock) -> None:
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    use_case = _use_case(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="定案日期不在可赴約區間內"):
        await use_case.execute(
            host_user_id=1, invite_id=1, payload=_request(finalized_date=_TODAY + timedelta(days=40))
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_past_date_within_range_will_raise_business_error(mock_db: AsyncMock) -> None:
    """定案日早於今天（即使仍在可赴約區間內）不可定案，不補登。"""
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=_invite_ns())
    use_case = _use_case(mock_db, invite_repo=invite_repo)

    with pytest.raises(BusinessError, match="定案日期不可早於今天"):
        await use_case.execute(host_user_id=1, invite_id=1, payload=_request(finalized_date=_TODAY - timedelta(days=1)))

    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_matching_guest_will_confirm_and_commit_once(mock_db: AsyncMock) -> None:
    matching_guest = _guest_ns(id=200, response=_response_ns())
    invite = _invite_ns(guests=[matching_guest])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_repo.get_by_host_and_id = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value, guests=[])
    )
    invite_location_repo = AsyncMock(spec=DateInviteLocationRepository)
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    use_case = _use_case(
        mock_db, invite_repo=invite_repo, invite_location_repo=invite_location_repo, guest_repo=guest_repo
    )

    result = await use_case.execute(host_user_id=1, invite_id=1, payload=_request())

    invite_location_repo.mark_finalized.assert_awaited_once()
    invite_id, link_id, snapshot = invite_location_repo.mark_finalized.await_args.args
    assert (invite_id, link_id, snapshot["name"]) == (1, 100, "測試餐廳")
    invite_repo.update_instance.assert_awaited_once_with(
        invite,
        {
            "status": DateInviteStatus.FINALIZED.value,
            "finalized_date": _FINAL_DATE,
            "finalized_period": DateInviteTimePeriod.EVENING.value,
        },
    )
    guest_repo.update_instance.assert_awaited_once_with(
        matching_guest, {"status": DateInviteGuestStatus.CONFIRMED.value}
    )
    assert result.status == DateInviteStatus.FINALIZED.value
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_guest_selected_different_location_will_not_confirm(mock_db: AsyncMock) -> None:
    non_matching_guest = _guest_ns(id=201, response=_response_ns(selected_location_id=999))
    invite = _invite_ns(guests=[non_matching_guest])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_repo.get_by_host_and_id = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value, guests=[])
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    use_case = _use_case(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    await use_case.execute(host_user_id=1, invite_id=1, payload=_request())

    guest_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_guest_not_responded_will_not_confirm(mock_db: AsyncMock) -> None:
    pending_guest = _guest_ns(id=202, status=DateInviteGuestStatus.PENDING.value, response=None)
    invite = _invite_ns(guests=[pending_guest])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_repo.get_by_host_and_id = AsyncMock(
        return_value=_invite_ns(status=DateInviteStatus.FINALIZED.value, guests=[])
    )
    guest_repo = AsyncMock(spec=DateInviteGuestRepository)
    use_case = _use_case(mock_db, invite_repo=invite_repo, guest_repo=guest_repo)

    await use_case.execute(host_user_id=1, invite_id=1, payload=_request())

    guest_repo.update_instance.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_execute_given_refetch_returns_none_will_raise_not_found(mock_db: AsyncMock) -> None:
    invite = _invite_ns(guests=[])
    invite_repo = AsyncMock(spec=DateInviteRepository)
    invite_repo.get_by_host_and_id_for_update = AsyncMock(return_value=invite)
    invite_repo.get_by_host_and_id = AsyncMock(return_value=None)
    use_case = _use_case(mock_db, invite_repo=invite_repo)

    with pytest.raises(NotFoundError, match="找不到該約會邀請任務"):
        await use_case.execute(host_user_id=1, invite_id=1, payload=_request())

    mock_db.commit.assert_not_awaited()
