"""模型清單（Model Inventory）：掃描 models 目錄並定期回報到 Redis，供 API 後台選擇模型與驗證參數。

只讀 safetensors 檔頭（tensor 名稱、形狀與訓練 metadata），不載入權重。
"""

import asyncio
import json
import logging
import re
import struct
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError

from workers.image_toon.contract import MODEL_INVENTORY_KEY
from workers.image_toon.presets import MODEL_FILENAME_PATTERN

logger = logging.getLogger(__name__)

type ModelKind = Literal["checkpoint", "lora"]
type ModelBase = Literal["sd15", "sdxl", "unknown"]

# 回報間隔需明顯小於 TTL；worker 停止或當機時清單會在 TTL 後消失，API 視為 worker 未上線
PUBLISH_INTERVAL_SECONDS = 60.0
INVENTORY_TTL_SECONDS = 180
_SUGGESTED_TAG_LIMIT = 8
# 超過此字數的標籤視為整句描述
_CAPTION_MIN_WORDS = 3
# safetensors 檔頭是 8 bytes 長度 + JSON；超過此大小視為損壞，避免讀入異常大量資料
_MAX_HEADER_BYTES = 100 * 1024 * 1024
# 各版本 SD 的 cross-attention context 維度：SD 1.5 = 768、SDXL = 2048
_CONTEXT_DIM_BASE: dict[int, ModelBase] = {768: "sd15", 2048: "sdxl"}
_VALID_FILENAME = re.compile(MODEL_FILENAME_PATTERN)


class ModelEntry(BaseModel):
    filename: str
    kind: ModelKind
    base: ModelBase
    size_bytes: int
    suggested_tags: list[str]


class ModelInventory(BaseModel):
    updated_at: datetime
    models: list[ModelEntry]


class InventoryScanner:
    """掃描 models 目錄；依檔案大小與修改時間快取，已掃過的檔案不重讀檔頭。"""

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._cache: dict[str, tuple[tuple[int, int], ModelEntry | None]] = {}

    def scan(self) -> ModelInventory:
        entries: list[ModelEntry] = []
        seen: set[str] = set()
        for path in sorted(self._models_dir.glob("*.safetensors")):
            seen.add(path.name)
            entry = self._entry(path)
            if entry is not None:
                entries.append(entry)
        for stale in self._cache.keys() - seen:
            del self._cache[stale]
        return ModelInventory(updated_at=datetime.now(UTC), models=entries)

    def _entry(self, path: Path) -> ModelEntry | None:
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        cached = self._cache.get(path.name)
        if cached is not None and cached[0] == signature:
            return cached[1]
        entry = _classify(path, stat.st_size)
        self._cache[path.name] = (signature, entry)
        return entry


async def publish_inventory_forever(redis: Redis, scanner: InventoryScanner, stop: asyncio.Event) -> None:
    """定期回報模型清單直到收到停止訊號；停止時刪除 key，讓 API 立刻得知 worker 已下線。

    與主迴圈並行執行：轉換在 thread 中進行，長時間的 job 不會讓清單過期。
    """
    try:
        while not stop.is_set():
            try:
                await _publish(redis, scanner)
            except (RedisError, OSError) as error:
                # Redis 或磁碟短暫異常不應停止回報；下一輪重試，期間清單可能過期
                logger.warning("模型清單回報失敗：%s", type(error).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=PUBLISH_INTERVAL_SECONDS)
            except TimeoutError:
                continue
    finally:
        try:
            await redis.delete(MODEL_INVENTORY_KEY)
        except RedisError as error:
            # 刪除失敗時清單仍會在 TTL 後過期
            logger.warning("刪除模型清單失敗：%s", type(error).__name__)


# ─────────────────────────────────────────────────────────────────────────────


async def _publish(redis: Redis, scanner: InventoryScanner) -> None:
    inventory = await asyncio.to_thread(scanner.scan)
    await redis.set(MODEL_INVENTORY_KEY, inventory.model_dump_json(), ex=INVENTORY_TTL_SECONDS)


def _classify(path: Path, size_bytes: int) -> ModelEntry | None:
    """判斷檔案是主模型還是 LoRA；檔名不合規則、檔頭損壞或無法辨識的檔案（例如 VAE）回傳 None。"""
    if not _VALID_FILENAME.fullmatch(path.name):
        logger.warning("略過檔名不合規則的模型檔（只允許英數字、底線、點與連字號）：%s", path.name)
        return None
    try:
        header = _read_header(path)
    except (OSError, ValueError) as error:
        logger.warning("無法讀取模型檔頭，已略過：%s（%s）", path.name, type(error).__name__)
        return None
    try:
        return _entry_from_header(path.name, size_bytes, header)
    except (AttributeError, TypeError, ValueError, KeyError) as error:
        # 單一檔頭內容異常（形狀或 metadata 型別錯誤）不可讓整輪清單回報中止
        logger.warning("模型檔頭內容異常，已略過：%s（%s）", path.name, type(error).__name__)
        return None


def _entry_from_header(filename: str, size_bytes: int, header: dict[str, Any]) -> ModelEntry | None:
    metadata = header.pop("__metadata__", None) or {}
    if not isinstance(metadata, dict):
        raise ValueError("__metadata__ 不是物件")
    if any(".lora_down." in key or ".lora_A." in key for key in header):
        return ModelEntry(
            filename=filename,
            kind="lora",
            base=_lora_base(header),
            size_bytes=size_bytes,
            suggested_tags=_suggested_tags(metadata),
        )
    if any(key.startswith("model.diffusion_model.") for key in header):
        return ModelEntry(
            filename=filename,
            kind="checkpoint",
            base=_checkpoint_base(header),
            size_bytes=size_bytes,
            suggested_tags=[],
        )
    return None


def _read_header(path: Path) -> dict[str, Any]:
    with path.open("rb") as file:
        prefix = file.read(8)
        if len(prefix) != 8:
            raise ValueError("檔案過短")
        (length,) = struct.unpack("<Q", prefix)
        if length > _MAX_HEADER_BYTES:
            raise ValueError("檔頭過大")
        header = json.loads(file.read(length))
    if not isinstance(header, dict):
        raise ValueError("檔頭格式錯誤")
    return header


def _checkpoint_base(header: dict[str, Any]) -> ModelBase:
    return _context_dim_base(
        header, lambda key: key.startswith("model.diffusion_model.") and "attn2.to_k.weight" in key
    )


def _lora_base(header: dict[str, Any]) -> ModelBase:
    return _context_dim_base(
        header, lambda key: "attn2" in key and "to_k" in key and ("lora_down" in key or "lora_A" in key)
    )


def _context_dim_base(header: dict[str, Any], matches: Callable[[str], bool]) -> ModelBase:
    """以 cross-attention to_k 的輸入維度判斷 SD 版本。"""
    for key, info in header.items():
        if matches(key) and isinstance(info, dict):
            shape = info.get("shape") or []
            if len(shape) >= 2:
                return _CONTEXT_DIM_BASE.get(int(shape[1]), "unknown")
    return "unknown"


def _suggested_tags(metadata: dict[str, Any]) -> list[str]:
    """kohya 訓練 metadata 的 ss_tag_frequency 中最常出現的標籤，可作為 trigger word 參考。"""
    raw = metadata.get("ss_tag_frequency")
    if not isinstance(raw, str):
        return []
    try:
        folders = json.loads(raw)
    except json.JSONDecodeError:
        return []
    counts: Counter[str] = Counter()
    for tags in folders.values() if isinstance(folders, dict) else []:
        if not isinstance(tags, dict):
            continue
        for tag, count in tags.items():
            if isinstance(count, int):
                counts[_tag_key(str(tag))] += count
    return [tag for tag, _ in counts.most_common(_SUGGESTED_TAG_LIMIT) if tag]


def _tag_key(tag: str) -> str:
    """一般標籤原樣保留；整句描述（例如 "foodphoto burger with ..."）只取第一個字，通常就是 trigger word。"""
    words = tag.strip().split()
    return words[0] if len(words) > _CAPTION_MIN_WORDS else tag.strip()
