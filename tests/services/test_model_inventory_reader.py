# tests/services/test_model_inventory_reader.py
"""ModelInventoryReader 單元測試（讀取 worker 回報的模型清單與驗證生成參數引用的檔案）。"""

import json
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis

from app.core.exceptions import BusinessError, ConflictError
from app.features.image_transform.constants import MODEL_INVENTORY_KEY
from app.features.image_transform.model_inventory import ModelInventoryReader
from app.features.image_transform.schemas.generation_params_schema import GenerationParams

_INVENTORY = {
    "updated_at": "2026-09-26T12:00:00Z",
    "models": [
        {"filename": "toon.safetensors", "kind": "checkpoint", "base": "sd15", "size_bytes": 1, "suggested_tags": []},
        {"filename": "xl.safetensors", "kind": "checkpoint", "base": "sdxl", "size_bytes": 1, "suggested_tags": []},
        {"filename": "food.safetensors", "kind": "lora", "base": "sd15", "size_bytes": 1, "suggested_tags": ["food"]},
    ],
}


def _reader(raw: str | None) -> tuple[ModelInventoryReader, AsyncMock]:
    redis = AsyncMock(spec=Redis)
    # redis-py 的 get 型別宣告為同步回傳 Awaitable，spec mock 會產生同步 MagicMock，需明確指定
    redis.get = AsyncMock(return_value=raw)
    return ModelInventoryReader(redis), redis


def _params(base_model: str, *loras: str) -> GenerationParams:
    return GenerationParams.model_validate(
        {
            "base_model": base_model,
            "loras": [{"file": lora} for lora in loras],
            "prompt": "food",
            "strength": 0.4,
            "steps": 20,
            "guidance_scale": 7.0,
        }
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_given_missing_key_will_report_worker_offline() -> None:
    reader, redis = _reader(None)

    inventory = await reader.get()

    redis.get.assert_awaited_once_with(MODEL_INVENTORY_KEY)
    assert (inventory.worker_online, inventory.updated_at, inventory.models) == (False, None, [])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_given_malformed_payload_will_report_worker_offline() -> None:
    reader, _ = _reader('{"models": "broken"}')

    assert (await reader.get()).worker_online is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_given_valid_payload_will_return_models() -> None:
    reader, _ = _reader(json.dumps(_INVENTORY))

    inventory = await reader.get()

    assert inventory.worker_online is True
    assert [entry.filename for entry in inventory.models] == ["toon.safetensors", "xl.safetensors", "food.safetensors"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_available_given_worker_offline_will_raise_conflict() -> None:
    reader, _ = _reader(None)

    with pytest.raises(ConflictError, match="worker 未上線"):
        await reader.ensure_available(_params("toon.safetensors"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_available_given_missing_wrong_kind_and_sdxl_files_will_list_every_problem() -> None:
    reader, _ = _reader(json.dumps(_INVENTORY))

    with pytest.raises(BusinessError) as error:
        await reader.ensure_available(_params("xl.safetensors", "toon.safetensors", "gone.safetensors"))

    message = error.value.message
    assert "xl.safetensors 不是 SD 1.5 模型" in message
    assert "toon.safetensors 不是LoRA" in message
    assert "伺服器上找不到LoRA：gone.safetensors" in message


@pytest.mark.unit
@pytest.mark.asyncio
async def test_ensure_available_given_compatible_files_will_pass() -> None:
    reader, _ = _reader(json.dumps(_INVENTORY))

    await reader.ensure_available(_params("toon.safetensors", "food.safetensors"))
