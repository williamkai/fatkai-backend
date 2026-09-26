# tests/services/test_image_transform_style_service.py
"""ImageTransformStyleService 單元測試（後台風格的新增、修改、刪除與模型檔檢查）。"""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.features.image_transform.model_inventory import ModelInventoryReader
from app.features.image_transform.repositories import ImageTransformStyleRepository
from app.features.image_transform.schemas.style_admin_schema import (
    ImageTransformStyleCreate,
    ImageTransformStyleUpdate,
)
from app.features.image_transform.services import ImageTransformStyleService

_PARAMS: dict[str, object] = {
    "base_model": "toon.safetensors",
    "prompt": "anime style food",
    "strength": 0.35,
    "steps": 20,
    "guidance_scale": 8.0,
}


def _style_row(**overrides: object) -> SimpleNamespace:
    data: dict[str, object] = {
        "id": 3,
        "code": "game_icon",
        "name": "遊戲圖示",
        "description": "",
        "is_active": True,
        "sort_order": 0,
        "params": _PARAMS,
        "created_at": datetime(2026, 9, 26, tzinfo=UTC),
        "updated_at": datetime(2026, 9, 26, tzinfo=UTC),
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _service() -> tuple[ImageTransformStyleService, AsyncMock, AsyncMock]:
    session = AsyncMock(spec=AsyncSession)
    style_repo = AsyncMock(spec=ImageTransformStyleRepository)
    style_repo.code_exists = AsyncMock(return_value=False)
    style_repo.get_not_deleted = AsyncMock(return_value=_style_row())
    service = ImageTransformStyleService(session=session, style_repo=style_repo, redis=AsyncMock(spec=Redis))
    service.inventory = AsyncMock(spec=ModelInventoryReader)
    return service, session, style_repo


def _create_input() -> ImageTransformStyleCreate:
    return ImageTransformStyleCreate.model_validate({"code": "game_icon", "name": "遊戲圖示", "params": _PARAMS})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_style_given_duplicate_code_will_raise_conflict_without_insert() -> None:
    service, session, style_repo = _service()
    style_repo.code_exists = AsyncMock(return_value=True)

    with pytest.raises(ConflictError, match="已存在"):
        await service.create_style(_create_input())

    style_repo.create.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_style_given_unavailable_models_will_raise_without_insert() -> None:
    service, session, style_repo = _service()
    service.inventory.ensure_available = AsyncMock(side_effect=BusinessError(message="伺服器上找不到主模型"))

    with pytest.raises(BusinessError):
        await service.create_style(_create_input())

    style_repo.create.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_style_given_valid_input_will_insert_json_params_and_commit_once() -> None:
    service, session, style_repo = _service()
    style_repo.create = AsyncMock(return_value=_style_row())

    result = await service.create_style(_create_input())

    created = style_repo.create.await_args.args[0]
    assert (created["code"], created["is_active"], created["params"]["base_model"]) == (
        "game_icon",
        True,
        "toon.safetensors",
    )
    session.commit.assert_awaited_once()
    assert (result.id, result.code) == (3, "game_icon")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_style_given_only_name_will_skip_model_check_and_update_set_fields() -> None:
    service, session, style_repo = _service()

    await service.update_style(3, ImageTransformStyleUpdate(name="新名稱"))

    cast(AsyncMock, service.inventory).ensure_available.assert_not_awaited()
    assert style_repo.update_instance.await_args.args[1] == {"name": "新名稱"}
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_style_given_missing_style_will_raise_not_found() -> None:
    service, session, style_repo = _service()
    style_repo.get_not_deleted = AsyncMock(return_value=None)

    with pytest.raises(NotFoundError):
        await service.update_style(3, ImageTransformStyleUpdate(name="新名稱"))

    style_repo.update_instance.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
def test_style_update_given_explicit_null_params_will_reject() -> None:
    with pytest.raises(ValueError, match="params 不可設為 null"):
        ImageTransformStyleUpdate.model_validate({"params": None})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_style_given_existing_style_will_soft_delete_and_commit() -> None:
    service, session, style_repo = _service()
    style_repo.soft_delete = AsyncMock(return_value=True)

    assert await service.delete_style(3) is True

    style_repo.soft_delete.assert_awaited_once_with(3)
    session.commit.assert_awaited_once()
