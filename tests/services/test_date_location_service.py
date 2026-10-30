# tests/services/test_date_location_service.py
"""DateLocationService 單元測試：host 地點庫 CRUD 與 owner-scope 規則。"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import ConflictError, NotFoundError
from app.features.date_invite.repositories import DateLocationRepository
from app.features.date_invite.schemas.location_schema import FinalizedLocationUpdate, LocationCreate, LocationUpdate
from app.features.date_invite.services.date_location_service import DateLocationService
from app.features.file.services import FileService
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


def _svc(
    mock_db: AsyncMock,
    location_repo: AsyncMock | None = None,
    file_service: AsyncMock | None = None,
) -> DateLocationService:
    return DateLocationService(
        mock_db,
        location_repo or AsyncMock(spec=DateLocationRepository),
        file_service or AsyncMock(spec=FileService),
    )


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
async def test_list_locations_given_host_will_paginate_by_host(mock_db: AsyncMock) -> None:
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
    location_repo.list_open_invites_using_location.return_value = []
    svc = _svc(mock_db, location_repo)

    result = await svc.delete_location(host_user_id=1, location_id=3)

    assert result is True
    location_repo.soft_delete.assert_awaited_once_with(3)
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_location_given_image_file_id_will_lock_file_before_create(mock_db: AsyncMock) -> None:
    """建立地點引用圖片時先鎖定 FileResource，避免與 Admin purge 並行時回 500。"""
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.create = AsyncMock(return_value=_location_ns(image_file_id=7))
    file_service = AsyncMock(spec=FileService)
    svc = _svc(mock_db, location_repo, file_service)

    await svc.create_location(host_user_id=1, obj_in=_location_create(name="店", image_file_id=7))

    file_service.get_referenceable_file_for_update.assert_awaited_once_with(user_id=1, file_id=7)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_location_given_purged_image_will_raise_not_found_without_create(mock_db: AsyncMock) -> None:
    """圖片已被 purge 刪除時回 404，不建立地點、不 commit。"""
    location_repo = AsyncMock(spec=DateLocationRepository)
    file_service = AsyncMock(spec=FileService)
    file_service.get_referenceable_file_for_update = AsyncMock(side_effect=NotFoundError(message="找不到該圖片檔案"))
    svc = _svc(mock_db, location_repo, file_service)

    with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
        await svc.create_location(host_user_id=1, obj_in=_location_create(name="店", image_file_id=7))

    location_repo.create.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_location_given_new_image_file_id_will_lock_file_before_update(mock_db: AsyncMock) -> None:
    """更新地點改用另一張圖片時同樣先鎖定 FileResource；清除圖片（null）不需鎖定。"""
    location_repo = AsyncMock(spec=DateLocationRepository)
    location_repo.get_by_host_and_id = AsyncMock(return_value=_location_ns())
    location_repo.update_instance = AsyncMock(return_value=_location_ns(image_file_id=8))
    file_service = AsyncMock(spec=FileService)
    svc = _svc(mock_db, location_repo, file_service)

    await svc.update_location(host_user_id=1, location_id=1, obj_in=_location_update(image_file_id=8))
    await svc.update_location(host_user_id=1, location_id=1, obj_in=_location_update(image_file_id=None))

    file_service.get_referenceable_file_for_update.assert_awaited_once_with(user_id=1, file_id=8)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_location_given_open_invite_references_will_raise_conflict_with_invites(
    mock_db: AsyncMock,
) -> None:
    repo = AsyncMock(spec=DateLocationRepository)
    repo.get_by_host_and_id.return_value = _location_ns()
    repo.list_open_invites_using_location.return_value = [(10, "週末出遊"), (11, "晚餐")]
    service = _svc(mock_db, repo)

    with pytest.raises(ConflictError) as error:
        await service.delete_location(1, 1)

    assert error.value.status_code == 409
    assert error.value.data == {"invites": [{"id": 10, "title": "週末出遊"}, {"id": 11, "title": "晚餐"}]}
    repo.list_open_invites_using_location.assert_awaited_once_with(1, 1)
    repo.soft_delete.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("file_only", [False, True])
async def test_update_finalized_location_given_image_file_will_lock_preserve_text_and_commit_once(
    mock_db: AsyncMock,
    legacy: bool,
    file_only: bool,
) -> None:
    location = _location_ns(name="原始名稱", image_url="https://example.com/old.jpg")
    snapshot = (
        None
        if legacy
        else {
            key: value
            for key, value in {**location.__dict__, "name": "定案名稱"}.items()
            if key in ("id", "name", "address", "note", "image_url", "image_file_id", "map_url")
        }
    )
    link = SimpleNamespace(location=location, location_snapshot=snapshot)
    repo = AsyncMock(spec=DateLocationRepository)
    repo.get_finalized_location_for_update.return_value = link
    files = AsyncMock(spec=FileService)
    service = _svc(mock_db, repo, files)
    files.get_referenceable_file_for_update.return_value = SimpleNamespace(url="https://example.com/file.jpg")
    payload = FinalizedLocationUpdate.model_validate(
        {"image_file_id": 7} if file_only else {"image_file_id": 7, "image_url": "https://example.com/new.jpg"}
    )

    result = await service.update_finalized_location(1, 3, payload)

    repo.get_finalized_location_for_update.assert_awaited_once_with(1, 3)
    files.get_referenceable_file_for_update.assert_awaited_once_with(user_id=1, file_id=7)
    assert result.name == ("原始名稱" if legacy else "定案名稱")
    assert result.image_file_id == 7
    assert result.image_url == "https://example.com/file.jpg"
    assert location.image_url == "https://example.com/old.jpg"
    assert snapshot is None or snapshot["image_url"] == "https://example.com/old.jpg"
    repo.update_finalized_snapshot.assert_awaited_once_with(link, result.model_dump(mode="json"))
    mock_db.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_finalized_location_given_unavailable_invite_will_raise_not_found_without_commit(
    mock_db: AsyncMock,
) -> None:
    repo = AsyncMock(spec=DateLocationRepository)
    repo.get_finalized_location_for_update.return_value = None
    files = AsyncMock(spec=FileService)
    service = _svc(mock_db, repo, files)

    with pytest.raises(NotFoundError):
        await service.update_finalized_location(1, 3, FinalizedLocationUpdate.model_validate({"image_file_id": 7}))

    files.get_referenceable_file_for_update.assert_not_awaited()
    repo.update_finalized_snapshot.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_finalized_location_given_unreferenceable_image_will_fail_before_snapshot_write(
    mock_db: AsyncMock,
) -> None:
    repo = AsyncMock(spec=DateLocationRepository)
    repo.get_finalized_location_for_update.return_value = SimpleNamespace(location_snapshot=None)
    files = AsyncMock(spec=FileService)
    files.get_referenceable_file_for_update.side_effect = NotFoundError(message="找不到該圖片檔案")
    service = _svc(mock_db, repo, files)

    with pytest.raises(NotFoundError, match="找不到該圖片檔案"):
        await service.update_finalized_location(1, 3, FinalizedLocationUpdate.model_validate({"image_file_id": 7}))

    repo.update_finalized_snapshot.assert_not_awaited()
    mock_db.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, {"image_url": None}, {"image_file_id": None}])
async def test_update_finalized_location_given_omitted_or_null_image_fields_will_preserve_or_clear_only_sent_fields(
    mock_db: AsyncMock,
    payload: dict[str, None],
) -> None:
    location = _location_ns(image_url="https://example.com/old.jpg", image_file_id=8)
    link = SimpleNamespace(
        location=location,
        location_snapshot={
            key: value
            for key, value in location.__dict__.items()
            if key in ("id", "name", "address", "note", "image_url", "image_file_id", "map_url")
        },
    )
    repo = AsyncMock(spec=DateLocationRepository)
    repo.get_finalized_location_for_update.return_value = link
    files = AsyncMock(spec=FileService)
    service = _svc(mock_db, repo, files)

    result = await service.update_finalized_location(1, 3, FinalizedLocationUpdate.model_validate(payload))

    assert result.image_url == (None if "image_url" in payload else location.image_url)
    assert result.image_file_id == (None if "image_file_id" in payload else 8)
    files.get_referenceable_file_for_update.assert_not_awaited()
    mock_db.commit.assert_awaited_once()
