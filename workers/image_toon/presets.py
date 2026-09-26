"""生成參數（Generation Params）：主模型、LoRA 與取樣參數。

正式執行時由 API 在 job 訊息中帶入完整參數（見 contract.py）；調參數工具（tune.py）則從 TOML 檔讀取多組參數比較。
"""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type SchedulerName = Literal["dpmpp_2m_karras", "euler_a"]

# 與 API 端 GenerationParams 的 seed 上限一致
MAX_SEED = 2**32 - 1
# 模型檔名只允許 models 目錄下的單一 .safetensors 檔名，杜絕路徑穿越
MODEL_FILENAME_PATTERN = r"^[A-Za-z0-9_.-]+\.safetensors$"


class LoraSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str = Field(pattern=MODEL_FILENAME_PATTERN)
    # LoRA 影響強度；0 等於不套用
    scale: float = Field(default=1.0, ge=0.0, le=2.0)


class GenerationParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    base_model: str = Field(pattern=MODEL_FILENAME_PATTERN)
    loras: tuple[LoraSpec, ...] = Field(default=(), max_length=5)
    prompt: str = Field(min_length=1, max_length=1000)
    negative_prompt: str = Field(default="", max_length=1000)
    # 越低越接近原圖，越高越像重新畫一張
    strength: float = Field(default=0.6, gt=0.0, le=1.0)
    # 實際執行步數約為 steps × strength
    steps: int = Field(default=20, ge=1, le=100)
    # 越高越貼近 prompt，過高畫面會過飽和
    guidance_scale: float = Field(default=7.0, ge=0.0, le=30.0)
    # 輸出長邊像素；SD 1.5 以 512 訓練，越大越慢
    size: int = Field(default=512, ge=256, le=1024, multiple_of=8)
    # 固定 seed 讓同一張圖每次結果一致；None 只用於調參檔，job 訊息一定帶整數
    seed: int | None = Field(default=42, ge=0, le=MAX_SEED)
    # Civitai／A1111 慣例：1 = 不跳過，動漫模型常用 2；None 等同 1
    clip_skip: int | None = Field(default=None, ge=1, le=4)
    scheduler: SchedulerName = "dpmpp_2m_karras"

    def model_files(self) -> list[str]:
        """此組參數引用的所有模型檔名（主模型在前）。"""
        return [self.base_model, *(lora.file for lora in self.loras)]


def load_presets(path: Path) -> dict[str, GenerationParams]:
    """讀取並驗證調參用的 TOML 檔；每個 [section] 名稱即為一組參數的名稱。"""
    with path.open("rb") as file:
        raw = tomllib.load(file)
    return {name: GenerationParams.model_validate(section) for name, section in raw.items()}
