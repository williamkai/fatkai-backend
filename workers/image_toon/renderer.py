"""依生成參數轉換圖片，並快取已載入的主模型；供 worker 主迴圈使用。"""

import gc
from pathlib import Path

from diffusers import StableDiffusionImg2ImgPipeline
from PIL import Image

from workers.image_toon.engine import configure_pipeline, load_pipeline, transform_image
from workers.image_toon.presets import GenerationParams, LoraSpec, SchedulerName

# 決定是否需要重新 configure 的參數組合：LoRA、clip_skip、scheduler
type _PipelineConfig = tuple[tuple[LoraSpec, ...], int | None, SchedulerName]


class ToonRenderer:
    """同時只保留一個主模型：主模型相同就沿用，LoRA 等設定相同就不重新設定。

    非 thread-safe；worker 一次只處理一筆 job。
    """

    def __init__(self, models_dir: Path, threads: int) -> None:
        self._models_dir = models_dir
        self._threads = threads
        self._pipe: StableDiffusionImg2ImgPipeline | None = None
        self._loaded_base_model: str | None = None
        self._config: _PipelineConfig | None = None

    def missing_model_files(self, params: GenerationParams) -> list[str]:
        return [name for name in params.model_files() if not (self._models_dir / name).is_file()]

    def render(self, params: GenerationParams, source: Image.Image) -> Image.Image:
        return transform_image(self._prepare(params), params, source)

    def _prepare(self, params: GenerationParams) -> StableDiffusionImg2ImgPipeline:
        if self._pipe is None or self._loaded_base_model != params.base_model:
            # 先釋放舊模型再載入，避免兩個主模型同時佔用記憶體
            self._pipe = None
            self._config = None
            gc.collect()
            self._pipe = load_pipeline(self._models_dir / params.base_model, self._threads)
            self._loaded_base_model = params.base_model
        config: _PipelineConfig = (params.loras, params.clip_skip, params.scheduler)
        if self._config != config:
            # 設定到一半失敗時，下一筆 job 必須重新設定
            self._config = None
            configure_pipeline(self._pipe, params, self._models_dir)
            self._config = config
        return self._pipe
