"""生成參數（Generation Params）：風格設定、試跑與 Job 快照共用。

欄位與範圍需與 workers/image_toon/presets.py 的 GenerationParams 一致。數值是傳給模型的超參數而非業務金額，
因此使用 float，不走 Decimal 路徑（見 ADR-0009）。
"""

from typing import Literal

from pydantic import ConfigDict, Field

from app.features.image_transform.constants import MAX_SEED
from app.shared.base_schema import AutoSchema

type Scheduler = Literal["dpmpp_2m_karras", "euler_a"]

# worker models 目錄下的單一 .safetensors 檔名，杜絕路徑穿越
_MODEL_FILENAME_PATTERN = r"^[A-Za-z0-9_.-]+\.safetensors$"
_MODEL_FILENAME_MAX_LENGTH = 255
MAX_LORAS = 5


class LoraSpec(AutoSchema):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(
        ..., pattern=_MODEL_FILENAME_PATTERN, max_length=_MODEL_FILENAME_MAX_LENGTH, description="LoRA 檔名"
    )
    scale: float = Field(default=1.0, ge=0.0, le=2.0, description="LoRA 影響強度；0 等於不套用")


class GenerationParams(AutoSchema):
    """完整生成參數；seed 為 null 時每次建立 Job 隨機決定。"""

    model_config = ConfigDict(extra="forbid")

    base_model: str = Field(
        ..., pattern=_MODEL_FILENAME_PATTERN, max_length=_MODEL_FILENAME_MAX_LENGTH, description="主模型檔名"
    )
    loras: list[LoraSpec] = Field(default_factory=list, max_length=MAX_LORAS, description="疊加的 LoRA")
    prompt: str = Field(..., min_length=1, max_length=1000, description="提示詞")
    negative_prompt: str = Field(default="", max_length=1000, description="負面提示詞")
    strength: float = Field(..., gt=0.0, le=1.0, description="轉換強度；越高越不像原圖")
    steps: int = Field(..., ge=1, le=100, description="取樣步數；實際執行約 steps × strength 步")
    guidance_scale: float = Field(..., ge=0.0, le=30.0, description="越高越貼近提示詞")
    size: int = Field(default=512, ge=256, le=1024, multiple_of=8, description="輸出長邊像素")
    seed: int | None = Field(default=None, ge=0, le=MAX_SEED, description="固定 seed；null 為每次隨機")
    clip_skip: int | None = Field(default=None, ge=1, le=4, description="Civitai 慣例：1 = 不跳過；null 等同 1")
    scheduler: Scheduler = Field(default="dpmpp_2m_karras", description="取樣器")

    def model_files(self) -> list[str]:
        """此組參數引用的所有模型檔名（主模型在前）。"""
        return [self.base_model, *(lora.file for lora in self.loras)]


class ResolvedGenerationParams(GenerationParams):
    """已決定實際 seed 的生成參數；存成 Job 快照並送給 worker。"""

    seed: int = Field(..., ge=0, le=MAX_SEED, description="實際使用的 seed")


class UserParams(AutoSchema):
    """一般使用者可調整、也會顯示在 Job 上的參數。"""

    strength: float = Field(..., description="轉換強度")
    steps: int = Field(..., description="取樣步數")
    guidance_scale: float = Field(..., description="提示詞貼合度")
    seed: int = Field(..., description="實際使用的 seed")
