# tests/schemas/test_date_invite_schema.py
"""date_invite schema validator 單元測試：狀態機前置驗證與 PATCH null 拒絕規則。"""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit
from app.features.date_invite.schemas.invite_schema import (
    InviteCreate,
    InviteLocationsBatchUpdate,
    InviteUpdate,
)


def _future(hours: int) -> datetime:
    return datetime.now(UTC) + timedelta(hours=hours)


def _guest_response_submit(**data: object) -> GuestResponseSubmit:
    return GuestResponseSubmit.model_validate(data)


def _invite_create(**data: object) -> InviteCreate:
    return InviteCreate.model_validate(data)


def _invite_update(**data: object) -> InviteUpdate:
    return InviteUpdate.model_validate(data)


def _invite_locations_batch_update(**data: object) -> InviteLocationsBatchUpdate:
    return InviteLocationsBatchUpdate.model_validate(data)


@pytest.mark.unit
def test_guest_response_submit_given_attending_true_missing_location_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="attending=True 時必須提供"):
        _guest_response_submit(attending=True, selected_time_slots=[{"date": "2026-01-20", "period": "evening"}])


@pytest.mark.unit
def test_guest_response_submit_given_attending_true_missing_time_slots_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="attending=True 時必須提供"):
        _guest_response_submit(attending=True, selected_location_id=1, selected_time_slots=[])


@pytest.mark.unit
def test_guest_response_submit_given_attending_false_with_location_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="attending=False 時不可提供"):
        _guest_response_submit(attending=False, selected_location_id=1)


@pytest.mark.unit
def test_guest_response_submit_given_attending_false_bare_will_pass() -> None:
    result = _guest_response_submit(attending=False, message="這次不方便")
    assert result.selected_location_id is None
    assert result.selected_time_slots == []


@pytest.mark.unit
def test_invite_create_given_end_before_start_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="available_end_at 必須晚於 available_start_at"):
        _invite_create(
            title="週末約會",
            available_start_at=_future(48),
            available_end_at=_future(1),
            expires_at=_future(96),
            locations=[{"location_id": 1}],
        )


@pytest.mark.unit
def test_invite_create_given_expires_at_not_future_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="expires_at 必須晚於現在時間"):
        _invite_create(
            title="週末約會",
            available_start_at=_future(1),
            available_end_at=_future(48),
            expires_at=_future(-1),
            locations=[{"location_id": 1}],
        )


@pytest.mark.unit
def test_invite_create_given_no_locations_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        _invite_create(
            title="週末約會",
            available_start_at=_future(1),
            available_end_at=_future(48),
            expires_at=_future(96),
            locations=[],
        )


@pytest.mark.unit
def test_invite_update_given_explicit_null_title_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="title 不可設為 null"):
        _invite_update(title=None)


@pytest.mark.unit
def test_invite_update_given_title_omitted_will_pass() -> None:
    result = _invite_update(style_extra=None)
    assert result.title is None
    assert "title" not in result.model_fields_set


@pytest.mark.unit
def test_invite_locations_batch_update_given_neither_field_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="locations 與 order 至少需提供一項"):
        _invite_locations_batch_update()


@pytest.mark.unit
def test_invite_locations_batch_update_given_order_only_will_pass() -> None:
    result = _invite_locations_batch_update(order=[1, 2, 3])
    assert result.locations is None
    assert result.order == [1, 2, 3]
