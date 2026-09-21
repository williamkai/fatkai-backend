# tests/services/test_date_location_service.py
"""DateLocationService 單元測試：host 地點庫 CRUD 與 owner-scope 規則。"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import NotFoundError
from app.features.date_invite.repositories import DateLocationRepository
from app.features.date_invite.schemas.location_schema import LocationCreate, LocationUpdate
from app.features.date_invite.services.date_location_service import DateLocationService
from app.shared.types import PaginationResult


def _location_ns(**overrides: object) -> SimpleNamespace:
    base = {
        "id": 1,
        "host_user_id": 1,
        "name": "測試餐廳",
        "address": None,
        "note": None,
        "image_url": None,
        "image_file_id": None,
        "map_url": None,
        "created_at": datetime(2026, 1, 15, tzinfo=UTC),
        "updated_at": datetime(2026, 1, 15, tzinfo=UTC),
        "deleted_at": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _svc(mock_db: AsyncMock, location_repo: AsyncMock | None = None) -> DateLocationService:
    return DateLocationService(mock_db, location_repo or AsyncMock(spec=DateLocationRepository))


def _location_create(**data: object) -> LocationCreate:
    return LocationCreate.model_validate(data)


def _location_update(**data: object) -> LocationUpdate:
    return LocationUpdate.model_validate(data)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_location_given_valid_will_create_and_commit(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.create = AsyncMock(return_value=_location_ns(name="新餐廳"))
    svc = _svc(mock_db, location_repo)

    result = await svc.create_location(host_user_id=1, obj_in=_location_create(name="新餐廳"))

    create_data = location_repo.create.await_args.args[0]
    assert create_data["host_user_id"] == 1
    assert create_data["name"] == "新餐廳"
    assert result.name == "新餐廳"
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_locations_will_paginate_by_host(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.paginate_by_host = AsyncMock(
        return_value=PaginationResult(items=[_location_ns()], total=1, page=1, per_page=20, total_pages=1)
    )
    svc = _svc(mock_db, location_repo)

    result = await svc.list_locations(host_user_id=1, page=1, per_page=20)

    location_repo.paginate_by_host.assert_awaited_once_with(1, page=1, per_page=20)
    assert result.total == 1
    assert result.items[0].name == "測試餐廳"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_location_given_not_owned_will_raise_not_found(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, location_repo)

    with pytest.raises(NotFoundError, match="找不到該地點"):
        await svc.update_location(host_user_id=1, location_id=999, obj_in=_location_update(name="改名"))

    location_repo.update_instance.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_location_given_owned_will_update_and_commit(mock_db: AsyncMock) -> None:
    location = _location_ns()
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=location)
    location_repo.update_instance = AsyncMock(return_value=_location_ns(name="改名"))
    svc = _svc(mock_db, location_repo)

    result = await svc.update_location(host_user_id=1, location_id=1, obj_in=_location_update(name="改名"))

    location_repo.update_instance.assert_awaited_once_with(location, {"name": "改名"})
    assert result.name == "改名"
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_location_given_not_owned_will_raise_not_found(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=None)
    svc = _svc(mock_db, location_repo)

    with pytest.raises(NotFoundError, match="找不到該地點"):
        await svc.delete_location(host_user_id=1, location_id=999)

    location_repo.soft_delete.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_location_given_owned_will_soft_delete_and_commit(mock_db: AsyncMock) -> None:
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=_location_ns(id=3))
    svc = _svc(mock_db, location_repo)

    result = await svc.delete_location(host_user_id=1, location_id=3)

    assert result is True
    location_repo.soft_delete.assert_awaited_once_with(3)
    mock_db.commit.assert_awaited_once()
