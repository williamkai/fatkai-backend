"""Stable Diffusion 1.5 圖轉圖引擎：依 StylePreset 載入模型並轉換單張圖片。

僅使用 CPU 與 float32；伺服器 CPU 只支援 AVX（無 AVX2），見 docs/operations/server-hardware.md。
"""

from pathlib import Path

import torch
from diffusers import (
    DPMSolverMultistepScheduler,
    EulerAncestralDiscreteScheduler,
    StableDiffusionImg2ImgPipeline,
)
from PIL import Image, ImageOps

from workers.image_toon.presets import StylePreset

# SD 的 latent 縮小 8 倍，輸入寬高必須是 8 的倍數
_LATENT_MULTIPLE = 8


def load_pipeline(base_model_path: Path, threads: int) -> StableDiffusionImg2ImgPipeline:
    """載入主模型；耗時且吃記憶體，同一個主模型只應載入一次，之後以 configure_pipeline 切換風格。"""
    torch.set_num_threads(threads)
    pipe = StableDiffusionImg2ImgPipeline.from_single_file(
        str(base_model_path),
        torch_dtype=torch.float32,
        safety_checker=None,
        requires_safety_checker=False,
    )
    return pipe.to("cpu")


def configure_pipeline(pipe: StableDiffusionImg2ImgPipeline, preset: StylePreset, models_dir: Path) -> None:
    """依 preset 設定 scheduler 與 LoRA；先卸除舊 LoRA，避免前一個風格殘留。"""
    if preset.scheduler == "dpmpp_2m_karras":
        pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config, use_karras_sigmas=True)
    else:
        pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(pipe.scheduler.config)

    pipe.unload_lora_weights()
    if not preset.loras:
        return
    adapter_names = [f"lora_{index}" for index in range(len(preset.loras))]
    for adapter_name, lora in zip(adapter_names, preset.loras, strict=True):
        pipe.load_lora_weights(str(models_dir), weight_name=lora.file, adapter_name=adapter_name)
    pipe.set_adapters(adapter_names, adapter_weights=[lora.scale for lora in preset.loras])


def transform_image(pipe: StableDiffusionImg2ImgPipeline, preset: StylePreset, source: Image.Image) -> Image.Image:
    """以 preset 參數轉換單張圖片；pipeline 需先經 configure_pipeline 設定。"""
    image = _fit_size(ImageOps.exif_transpose(source).convert("RGB"), preset.size)
    generator = torch.Generator(device="cpu").manual_seed(preset.seed)
    with torch.inference_mode():
        result = pipe(
            prompt=preset.prompt,
            negative_prompt=preset.negative_prompt or None,
            image=image,
            strength=preset.strength,
            num_inference_steps=preset.steps,
            guidance_scale=preset.guidance_scale,
            clip_skip=preset.clip_skip,
            generator=generator,
        )
    return result.images[0]


# ─────────────────────────────────────────────────────────────────────────────


def _fit_size(image: Image.Image, long_side: int) -> Image.Image:
    """等比縮放到長邊為 long_side，寬高再向下取到 8 的倍數。"""
    scale = long_side / max(image.size)
    width = max(_LATENT_MULTIPLE, int(image.width * scale) // _LATENT_MULTIPLE * _LATENT_MULTIPLE)
    height = max(_LATENT_MULTIPLE, int(image.height * scale) // _LATENT_MULTIPLE * _LATENT_MULTIPLE)
    return image.resize((width, height), Image.Resampling.LANCZOS)
