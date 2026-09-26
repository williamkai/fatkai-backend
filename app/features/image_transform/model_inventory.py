from loguru import logger
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import BusinessError, ConflictError, RedisUnavailableError
from app.features.image_transform.constants import MODEL_INVENTORY_KEY
from app.features.image_transform.schemas.generation_params_schema import GenerationParams
from app.features.image_transform.schemas.model_inventory_schema import (
    ImageTransformModelInventory,
    ModelEntry,
    ModelKind,
    WorkerModelInventory,
)

_OFFLINE_MESSAGE = "圖片轉換 worker 未上線，無法確認伺服器上的模型檔；請先啟動 worker 再儲存"
_KIND_LABEL: dict[ModelKind, str] = {"checkpoint": "主模型", "lora": "LoRA"}


class ModelInventoryReader:
    """讀取 worker 回報的模型清單（Redis key 帶 TTL，不存在代表 worker 未上線），並驗證生成參數引用的檔案。"""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def get(self) -> ImageTransformModelInventory:
        try:
            raw = await self.redis.get(MODEL_INVENTORY_KEY)
        except RedisError as error:
            raise RedisUnavailableError() from error
        if raw is None:
            return ImageTransformModelInventory(worker_online=False, models=[])
        try:
            inventory = WorkerModelInventory.model_validate_json(raw)
        except ValidationError:
            logger.warning("worker 回報的模型清單格式無法解析，視為未上線")
            return ImageTransformModelInventory(worker_online=False, models=[])
        return ImageTransformModelInventory(
            worker_online=True, updated_at=inventory.updated_at, models=inventory.models
        )

    async def ensure_available(self, params: GenerationParams) -> None:
        """確認主模型與每個 LoRA 都在清單中、類型正確且為 SD 1.5；worker 未上線時拒絕寫入。"""
        inventory = await self.get()
        if not inventory.worker_online:
            raise ConflictError(message=_OFFLINE_MESSAGE)
        by_name = {entry.filename: entry for entry in inventory.models}
        problems = [_problem(by_name.get(params.base_model), params.base_model, "checkpoint")]
        problems.extend(_problem(by_name.get(lora.file), lora.file, "lora") for lora in params.loras)
        messages = [problem for problem in problems if problem is not None]
        if messages:
            raise BusinessError(message="；".join(messages))


# ─────────────────────────────────────────────────────────────────────────────


def _problem(entry: ModelEntry | None, filename: str, expected: ModelKind) -> str | None:
    label = _KIND_LABEL[expected]
    if entry is None:
        return f"伺服器上找不到{label}：{filename}"
    if entry.kind != expected:
        return f"{filename} 不是{label}"
    if entry.base != "sd15":
        return f"{filename} 不是 SD 1.5 模型，無法使用"
    return None
