# tests/schemas/test_date_invite_schema.py
"""date_invite schema validator 單元測試：狀態機前置驗證與 PATCH null 拒絕規則。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, ValidationError

from app.features.date_invite.schemas.guest_public_schema import GuestResponseSubmit
from app.features.date_invite.schemas.invite_schema import (
    InviteCreate,
    InviteListRead,
    InviteLocationRead,
    InviteLocationsBatchUpdate,
    InviteUpdate,
)
from app.features.date_invite.schemas.location_schema import LocationCreate, LocationUpdate
from app.shared.constants import DateInviteStatus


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
def test_invite_update_given_expires_at_in_past_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="expires_at 必須晚於現在時間"):
        _invite_update(expires_at=_future(-1))


@pytest.mark.unit
def test_invite_update_given_expires_at_in_future_will_pass() -> None:
    assert _invite_update(expires_at=_future(24)).expires_at is not None


@pytest.mark.unit
def test_guest_response_submit_given_duplicate_time_slots_will_raise_validation_error() -> None:
    slot = {"date": "2026-01-20", "period": "evening"}
    with pytest.raises(ValidationError, match="selected_time_slots 不可包含重複"):
        _guest_response_submit(attending=True, selected_location_id=1, selected_time_slots=[slot, dict(slot)])


@pytest.mark.unit
def test_guest_response_submit_given_same_date_different_period_will_pass() -> None:
    result = _guest_response_submit(
        attending=True,
        selected_location_id=1,
        selected_time_slots=[
            {"date": "2026-01-20", "period": "evening"},
            {"date": "2026-01-20", "period": "morning"},
        ],
    )
    assert len(result.selected_time_slots) == 2


@pytest.mark.unit
def test_invite_read_given_status_string_will_serialize_same_json_value() -> None:
    data = InviteListRead.model_validate(
        {
            "id": 1,
            "title": "t",
            "status": "open",
            "available_start_at": _future(1),
            "available_end_at": _future(2),
            "expires_at": _future(3),
            "finalized_date": None,
            "finalized_period": None,
            "style": "normal",
            "created_at": _future(0),
        }
    )
    assert data.status is DateInviteStatus.OPEN
    assert data.model_dump(mode="json")["status"] == "open"


@pytest.mark.unit
def test_invite_locations_batch_update_given_neither_field_will_raise_validation_error() -> None:
    with pytest.raises(ValidationError, match="locations 與 order 至少需提供一項"):
        _invite_locations_batch_update()


@pytest.mark.unit
def test_invite_locations_batch_update_given_order_only_will_pass() -> None:
    result = _invite_locations_batch_update(order=[1, 2, 3])
    assert result.locations is None
    assert result.order == [1, 2, 3]


@pytest.mark.unit
def test_invite_create_given_duplicate_location_ids_will_raise_validation_error() -> None:
    """候選地點 location_id 重複要在 Schema 階段回 422，而不是撞唯一約束變成 500。"""
    with pytest.raises(ValidationError, match="locations 不可包含重複的 location_id"):
        _invite_create(
            title="週末約會",
            available_start_at=_future(48),
            available_end_at=_future(72),
            expires_at=_future(96),
            locations=[{"location_id": 3}, {"location_id": 5}, {"location_id": 3}],
        )


@pytest.mark.unit
def test_invite_create_given_distinct_location_ids_will_pass() -> None:
    result = _invite_create(
        title="週末約會",
        available_start_at=_future(48),
        available_end_at=_future(72),
        expires_at=_future(96),
        locations=[{"location_id": 3}, {"location_id": 5}],
    )
    assert [loc.location_id for loc in result.locations] == [3, 5]


@pytest.mark.unit
def test_invite_create_given_window_entirely_in_past_will_raise_validation_error() -> None:
    """可赴約區間的結束時間不可早於現在（避免建立一個沒有任何可選日期的邀請）。"""
    with pytest.raises(ValidationError, match="available_end_at 不可早於現在"):
        _invite_create(
            title="週末約會",
            available_start_at=_future(-72),
            available_end_at=_future(-24),
            expires_at=_future(96),
            locations=[{"location_id": 1}],
        )


def _invite_location_ns(*, is_finalized: bool, snapshot: dict[str, object] | None) -> SimpleNamespace:
    live = SimpleNamespace(
        id=1, name="改過的新名稱", address="新地址", note=None, image_url=None, image_file_id=None, map_url=None
    )
    return SimpleNamespace(
        id=100,
        location=live,
        location_snapshot=snapshot,
        custom_message=None,
        is_finalized=is_finalized,
        sort_order=0,
    )


_SNAPSHOT = {
    "id": 1,
    "name": "定案時的名稱",
    "address": "定案時地址",
    "note": None,
    "image_url": None,
    "image_file_id": None,
    "map_url": None,
}


@pytest.mark.unit
def test_invite_location_read_given_finalized_link_with_snapshot_will_show_snapshot() -> None:
    """定案地點顯示定案當下的快照，之後修改地點庫項目不影響已定案的邀請。"""
    result = InviteLocationRead.model_validate(_invite_location_ns(is_finalized=True, snapshot=_SNAPSHOT))

    assert result.location.name == "定案時的名稱"
    assert result.is_finalized is True


@pytest.mark.unit
@pytest.mark.parametrize(
    ("is_finalized", "snapshot"),
    [(False, _SNAPSHOT), (True, None)],
    ids=["not-finalized", "legacy-finalized-without-snapshot"],
)
def test_invite_location_read_given_no_applicable_snapshot_will_show_live_location(
    is_finalized: bool, snapshot: dict[str, object] | None
) -> None:
    result = InviteLocationRead.model_validate(_invite_location_ns(is_finalized=is_finalized, snapshot=snapshot))

    assert result.location.name == "改過的新名稱"


@pytest.mark.unit
@pytest.mark.parametrize("schema", (LocationCreate, LocationUpdate))
@pytest.mark.parametrize("field", ("image_url", "map_url"))
@pytest.mark.parametrize(
    "value",
    (
        "javascript:alert(1)",
        "data:text/html;base64,AAAA",
        "ftp://example.com/a",
        "//example.com/a",
        "example.com",
        "http://",
        "",
    ),
)
def test_location_url_given_non_http_value_will_reject(schema: type[BaseModel], field: str, value: str) -> None:
    """image_url／map_url 只接受 http/https，避免訪客端 href 綁定 javascript: 等 scheme。"""
    payload: dict[str, object] = {"name": "咖啡廳", field: value}

    with pytest.raises(ValidationError, match="網址必須是 http 或 https 開頭"):
        schema.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize("schema", (LocationCreate, LocationUpdate))
@pytest.mark.parametrize("value", ("https://maps.app.goo.gl/abc", "HTTP://example.com/a?b=1", None))
def test_location_url_given_http_or_null_will_accept(schema: type[BaseModel], value: str | None) -> None:
    result = schema.model_validate({"name": "咖啡廳", "map_url": value, "image_url": value})

    assert result.model_dump()["map_url"] == value
    assert result.model_dump()["image_url"] == value
