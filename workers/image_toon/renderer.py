"""依風格名稱轉換圖片，並快取已載入的主模型；供 worker 主迴圈使用。"""

import gc
from pathlib import Path

from diffusers import StableDiffusionImg2ImgPipeline
from PIL import Image

from workers.image_toon.engine import configure_pipeline, load_pipeline, transform_image
from workers.image_toon.presets import StylePreset


class ToonRenderer:
    """同時只保留一個主模型：同風格連續處理不重新設定，換主模型時先釋放舊的再載入。

    非 thread-safe；worker 一次只處理一筆 job。
    """

    def __init__(self, presets: dict[str, StylePreset], models_dir: Path, threads: int) -> None:
        self._presets = presets
        self._models_dir = models_dir
        self._threads = threads
        self._pipe: StableDiffusionImg2ImgPipeline | None = None
        self._loaded_base_model: str | None = None
        self._configured_style: str | None = None

    def supports(self, style: str) -> bool:
        return style in self._presets

    def missing_model_files(self) -> list[str]:
        """列出 presets.toml 引用但 models 目錄中不存在的檔名，供啟動時提早失敗。"""
        filenames = {preset.base_model for preset in self._presets.values()}
        filenames.update(lora.file for preset in self._presets.values() for lora in preset.loras)
        return sorted(name for name in filenames if not (self._models_dir / name).is_file())

    def render(self, style: str, source: Image.Image) -> Image.Image:
        preset = self._presets[style]
        return transform_image(self._prepare(style, preset), preset, source)

    def _prepare(self, style: str, preset: StylePreset) -> StableDiffusionImg2ImgPipeline:
        if self._pipe is None or self._loaded_base_model != preset.base_model:
            # 先釋放舊模型再載入，避免兩個主模型同時佔用記憶體
            self._pipe = None
            self._configured_style = None
            gc.collect()
            self._pipe = load_pipeline(self._models_dir / preset.base_model, self._threads)
            self._loaded_base_model = preset.base_model
        if self._configured_style != style:
            # 設定到一半失敗時，下一筆 job 必須重新設定
            self._configured_style = None
            configure_pipeline(self._pipe, preset, self._models_dir)
            self._configured_style = style
        return self._pipe
