# tests/services/test_image_transform_style_service.py
"""ImageTransformStyleService 單元測試（後台風格的新增、修改、刪除與模型檔檢查）。"""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessError, ConflictError, DatabaseError, NotFoundError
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


def _raise_db_unique_violation(*_args: object, **_kwargs: object) -> None:
    raise DatabaseError() from IntegrityError("unique violation", {}, Exception())


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_style_given_concurrent_duplicate_code_will_raise_conflict_not_db_error() -> None:
    """L-067：pre-check 通過後另一請求搶先建立同 code，唯一索引擋下時回 409，而非 500 DB_ERROR。"""
    service, session, style_repo = _service()
    style_repo.code_exists = AsyncMock(return_value=False)
    style_repo.create = AsyncMock(side_effect=_raise_db_unique_violation)

    with pytest.raises(ConflictError, match="已存在"):
        await service.create_style(_create_input())

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_style_given_non_unique_db_error_will_keep_database_error() -> None:
    """只有唯一性衝突轉成 409；其他資料庫錯誤維持 DatabaseError。"""
    service, _session, style_repo = _service()
    style_repo.code_exists = AsyncMock(return_value=False)
    style_repo.create = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await service.create_style(_create_input())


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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_create_style_given_response_read_fails_will_not_commit() -> None:
    """L-068：回傳內容要在 commit 前組好；讀取失敗走 rollback，不留下 caller 收到 500 卻已建立的 Style。"""
    service, session, style_repo = _service()
    style_repo.create = AsyncMock(return_value=SimpleNamespace(id=3))
    style_repo.get_not_deleted = AsyncMock(side_effect=DatabaseError())

    with pytest.raises(DatabaseError):
        await service.create_style(_create_input())

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_style_given_response_read_fails_will_not_commit() -> None:
    service, session, style_repo = _service()
    style_repo.get_not_deleted = AsyncMock(side_effect=[_style_row(), DatabaseError()])

    with pytest.raises(DatabaseError):
        await service.update_style(3, ImageTransformStyleUpdate.model_validate({"name": "新名稱"}))

    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_style_given_params_will_validate_against_inventory_before_writing() -> None:
    """R-106：更新帶 params 時必須先確認模型清單，且驗證發生在寫入之前。"""
    service, session, style_repo = _service()
    order: list[str] = []
    service.inventory.ensure_available = AsyncMock(side_effect=lambda *_: order.append("inventory"))
    style_repo.update_instance = AsyncMock(side_effect=lambda *_: order.append("write"))

    await service.update_style(3, ImageTransformStyleUpdate.model_validate({"params": _PARAMS}))

    assert order == ["inventory", "write"]
    session.commit.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_style_given_inventory_rejects_will_not_write_or_commit() -> None:
    service, session, style_repo = _service()
    service.inventory.ensure_available = AsyncMock(side_effect=BusinessError(message="找不到 LoRA"))

    with pytest.raises(BusinessError):
        await service.update_style(3, ImageTransformStyleUpdate.model_validate({"params": _PARAMS}))

    style_repo.update_instance.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_update_style_given_no_params_will_skip_inventory_check() -> None:
    """只改名稱、排序等欄位不需要 worker 在線，不查模型清單。"""
    service, _session, _style_repo = _service()
    service.inventory.ensure_available = AsyncMock()

    await service.update_style(3, ImageTransformStyleUpdate.model_validate({"name": "新名稱"}))

    service.inventory.ensure_available.assert_not_awaited()
