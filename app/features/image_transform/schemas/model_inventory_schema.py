from datetime import datetime
from typing import Literal

from pydantic import Field

from app.shared.base_schema import AutoSchema

type ModelKind = Literal["checkpoint", "lora"]
type ModelBase = Literal["sd15", "sdxl", "unknown"]


class ModelEntry(AutoSchema):
    filename: str = Field(..., description="模型檔名")
    kind: ModelKind = Field(..., description="checkpoint = 主模型；lora = LoRA")
    base: ModelBase = Field(..., description="模型版本；只有 sd15 可用")
    size_bytes: int = Field(..., description="檔案大小（bytes）")
    suggested_tags: list[str] = Field(
        default_factory=list, description="LoRA 訓練標籤中最常出現者，可作為 trigger word"
    )


class WorkerModelInventory(AutoSchema):
    """worker 寫入 Redis 的原始清單格式（workers/image_toon/inventory.py 的 ModelInventory）。"""

    updated_at: datetime
    models: list[ModelEntry]


class ImageTransformModelInventory(AutoSchema):
    worker_online: bool = Field(..., description="模型清單是否在有效期限內（worker 是否上線）")
    updated_at: datetime | None = Field(default=None, description="worker 最後回報時間")
    models: list[ModelEntry] = Field(..., description="可用模型清單")
