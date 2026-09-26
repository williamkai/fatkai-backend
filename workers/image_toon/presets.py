"""風格設定集（Style Preset）：每種風格使用的模型與生成參數，來源為同目錄的 presets.toml。

調參數腳本（tune.py）與之後的 worker 共用同一份設定，調好的參數直接寫回 presets.toml 即可上線。
"""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type SchedulerName = Literal["dpmpp_2m_karras", "euler_a"]

DEFAULT_PRESETS_PATH = Path(__file__).with_name("presets.toml")
# 模型檔名只允許 models 目錄下的單一 .safetensors 檔名，杜絕路徑穿越
_MODEL_FILENAME_PATTERN = r"^[\w.-]+\.safetensors$"


class LoraSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str = Field(pattern=_MODEL_FILENAME_PATTERN)
    # LoRA 影響強度；0 等於不套用
    scale: float = Field(default=1.0, ge=0.0, le=2.0)


class StylePreset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    base_model: str = Field(pattern=_MODEL_FILENAME_PATTERN)
    loras: tuple[LoraSpec, ...] = ()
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
    # 固定 seed 讓同一張圖每次結果一致
    seed: int = Field(default=42, ge=0)
    # Civitai／A1111 慣例：1 = 不跳過，動漫模型常用 2；None 等同 1
    clip_skip: int | None = Field(default=None, ge=1, le=4)
    scheduler: SchedulerName = "dpmpp_2m_karras"


def load_presets(path: Path = DEFAULT_PRESETS_PATH) -> dict[str, StylePreset]:
    """讀取並驗證 presets.toml；每個 [section] 名稱即為風格名稱，需與 API 的 ImageTransformStyle 值一致。"""
    with path.open("rb") as file:
        raw = tomllib.load(file)
    return {name: StylePreset.model_validate(section) for name, section in raw.items()}
