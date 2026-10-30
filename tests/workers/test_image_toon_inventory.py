# tests/workers/test_image_toon_inventory.py
"""image_toon worker 模型清單掃描的單元測試：只讀 safetensors 檔頭，不需要真實模型。"""

import json
import struct
from pathlib import Path

import pytest

from workers.image_toon.inventory import InventoryScanner

_SD15_UNET_KEY = "model.diffusion_model.input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight"
_SD15_LORA_KEY = "lora_unet_down_blocks_0_attentions_0_transformer_blocks_0_attn2_to_k.lora_down.weight"


def _write_safetensors(path: Path, tensors: dict[str, list[int]], metadata: dict[str, str] | None = None) -> None:
    """寫出只有檔頭的 safetensors：8 bytes 長度 + JSON 檔頭（掃描不讀權重本體）。"""
    header: dict[str, object] = {
        key: {"dtype": "F16", "shape": shape, "data_offsets": [0, 0]} for key, shape in tensors.items()
    }
    if metadata is not None:
        header["__metadata__"] = metadata
    raw = json.dumps(header).encode()
    path.write_bytes(struct.pack("<Q", len(raw)) + raw)


@pytest.mark.unit
def test_scan_given_sd15_checkpoint_and_sdxl_lora_will_classify_kind_and_base(tmp_path: Path) -> None:
    _write_safetensors(tmp_path / "toon.safetensors", {_SD15_UNET_KEY: [320, 768]})
    _write_safetensors(tmp_path / "xl_style.safetensors", {_SD15_LORA_KEY: [32, 2048]})

    models = InventoryScanner(tmp_path).scan().models

    assert [(m.filename, m.kind, m.base) for m in models] == [
        ("toon.safetensors", "checkpoint", "sd15"),
        ("xl_style.safetensors", "lora", "sdxl"),
    ]


@pytest.mark.unit
def test_scan_given_lora_tag_metadata_will_suggest_top_tags_and_collapse_captions(tmp_path: Path) -> None:
    tags = {"10_food": {"cuisineer": 100, "food focus": 60}, "5_extra": {"cuisineer": 5, "plate": 3}}
    captions = {"1_x": {"foodphoto burger with cheese": 1, "foodphoto fresh basil pesto": 1}}
    _write_safetensors(tmp_path / "a.safetensors", {_SD15_LORA_KEY: [8, 768]}, {"ss_tag_frequency": json.dumps(tags)})
    _write_safetensors(
        tmp_path / "b.safetensors", {_SD15_LORA_KEY: [8, 768]}, {"ss_tag_frequency": json.dumps(captions)}
    )

    by_name = {m.filename: m.suggested_tags for m in InventoryScanner(tmp_path).scan().models}

    assert by_name == {"a.safetensors": ["cuisineer", "food focus", "plate"], "b.safetensors": ["foodphoto"]}


@pytest.mark.unit
def test_scan_given_invalid_name_corrupt_or_unknown_file_will_skip_it(tmp_path: Path) -> None:
    _write_safetensors(tmp_path / "has space.safetensors", {_SD15_UNET_KEY: [320, 768]})
    (tmp_path / "corrupt.safetensors").write_bytes(b"\x00\x01")
    _write_safetensors(tmp_path / "vae.safetensors", {"decoder.conv_in.weight": [512, 4]})

    assert InventoryScanner(tmp_path).scan().models == []


@pytest.mark.unit
def test_scan_given_removed_file_will_drop_it_from_next_scan(tmp_path: Path) -> None:
    path = tmp_path / "toon.safetensors"
    _write_safetensors(path, {_SD15_UNET_KEY: [320, 768]})
    scanner = InventoryScanner(tmp_path)
    assert len(scanner.scan().models) == 1

    path.unlink()

    assert scanner.scan().models == []


class _DictRedis:
    """最小 Redis 替身：只支援 worker 回報與 API 讀取用到的 set／get／delete。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttl: dict[str, int | None] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value
        self.ttl[key] = ex

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_worker_published_inventory_given_api_reader_will_parse_same_models_and_go_offline_on_stop(
    tmp_path: Path,
) -> None:
    """Worker 實際回報的 JSON 必須能被 API 的 ModelInventoryReader 解析（跨端 payload 契約），
    且 worker 停止刪除 key 後 API 立刻視為未上線。"""
    import asyncio

    from app.features.image_transform.constants import MODEL_INVENTORY_KEY as API_KEY
    from app.features.image_transform.model_inventory import ModelInventoryReader
    from workers.image_toon.contract import MODEL_INVENTORY_KEY as WORKER_KEY
    from workers.image_toon.inventory import INVENTORY_TTL_SECONDS, publish_inventory_forever

    _write_safetensors(tmp_path / "toon.safetensors", {_SD15_UNET_KEY: [320, 768]})
    _write_safetensors(tmp_path / "food.safetensors", {_SD15_LORA_KEY: [32, 768]})
    redis = _DictRedis()
    reader = ModelInventoryReader(redis)  # type: ignore[arg-type]
    stop = asyncio.Event()

    assert API_KEY == WORKER_KEY
    task = asyncio.create_task(publish_inventory_forever(redis, InventoryScanner(tmp_path), stop))  # type: ignore[arg-type]
    for _ in range(100):
        if WORKER_KEY in redis.store:
            break
        await asyncio.sleep(0.01)
    online = await reader.get()
    stop.set()
    await task
    offline = await reader.get()

    assert redis.ttl[WORKER_KEY] == INVENTORY_TTL_SECONDS  # 停止前持續以固定 TTL 回報，Worker 異常消失時 key 自動過期
    assert online.worker_online is True
    assert [(m.filename, m.kind, m.base) for m in online.models] == [
        ("food.safetensors", "lora", "sd15"),
        ("toon.safetensors", "checkpoint", "sd15"),
    ]
    assert offline.worker_online is False


def _write_raw_header(path: Path, header: dict[str, object]) -> None:
    raw = json.dumps(header).encode()
    path.write_bytes(struct.pack("<Q", len(raw)) + raw)


@pytest.mark.unit
@pytest.mark.parametrize("bad_metadata", [["x"], "text", 5], ids=["list", "str", "int"])
def test_scan_given_non_dict_metadata_will_skip_only_that_file(tmp_path: Path, bad_metadata: object) -> None:
    lora = {"dtype": "F16", "shape": [8, 768], "data_offsets": [0, 0]}
    _write_raw_header(tmp_path / "bad.safetensors", {_SD15_LORA_KEY: lora, "__metadata__": bad_metadata})
    _write_safetensors(tmp_path / "good.safetensors", {_SD15_UNET_KEY: [320, 768]})

    models = InventoryScanner(tmp_path).scan().models

    assert [m.filename for m in models] == ["good.safetensors"]


@pytest.mark.unit
def test_scan_given_malformed_tensor_shape_will_skip_only_that_file(tmp_path: Path) -> None:
    broken = {"dtype": "F16", "shape": ["a", "b"], "data_offsets": [0, 0]}
    _write_raw_header(tmp_path / "broken.safetensors", {_SD15_UNET_KEY: broken})
    _write_safetensors(tmp_path / "good.safetensors", {_SD15_LORA_KEY: [8, 768]})

    models = InventoryScanner(tmp_path).scan().models

    assert [m.filename for m in models] == ["good.safetensors"]
