"""Stable Diffusion 1.5 圖轉圖引擎：依生成參數載入模型並轉換單張圖片。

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

from workers.image_toon.presets import GenerationParams

# SD 的 latent 縮小 8 倍，輸入寬高必須是 8 的倍數
_LATENT_MULTIPLE = 8
# 保存 text encoder 完整層數，切換 clip_skip 時由此還原
_FULL_LAYERS_KEY = "_image_toon_full_layers"
# transformers 5 的 CLIPTextModel 已無 text_model 這層，但 diffusers 轉換 kohya LoRA 後的 key 仍帶此前綴
_LEGACY_TEXT_ENCODER_PREFIX = "text_encoder.text_model."
_TEXT_ENCODER_PREFIX = "text_encoder."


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


def configure_pipeline(pipe: StableDiffusionImg2ImgPipeline, params: GenerationParams, models_dir: Path) -> None:
    """依參數設定 scheduler 與 LoRA；先卸除舊 LoRA，避免前一個風格殘留。"""
    if params.scheduler == "dpmpp_2m_karras":
        pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config, use_karras_sigmas=True)
    else:
        pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(pipe.scheduler.config)

    # 先卸除再截短：截短後被移出的層不會被卸除，還原層數時舊 LoRA 會重新生效
    pipe.unload_lora_weights()
    _apply_clip_skip(pipe, params.clip_skip)
    if not params.loras:
        return
    adapter_names = [f"lora_{index}" for index in range(len(params.loras))]
    for adapter_name, lora in zip(adapter_names, params.loras, strict=True):
        _load_lora(pipe, models_dir, lora.file, adapter_name)
    pipe.set_adapters(adapter_names, adapter_weights=[lora.scale for lora in params.loras])


def transform_image(pipe: StableDiffusionImg2ImgPipeline, params: GenerationParams, source: Image.Image) -> Image.Image:
    """以生成參數轉換單張圖片；pipeline 需先經 configure_pipeline 設定。"""
    image = _fit_size(ImageOps.exif_transpose(source).convert("RGB"), params.size)
    generator = torch.Generator(device="cpu")
    # seed 為 None（僅調參檔會出現）時隨機
    if params.seed is None:
        generator.seed()
    else:
        generator.manual_seed(params.seed)
    with torch.inference_mode():
        result = pipe(
            prompt=params.prompt,
            negative_prompt=params.negative_prompt or None,
            image=image,
            strength=params.strength,
            num_inference_steps=params.steps,
            guidance_scale=params.guidance_scale,
            generator=generator,
        )
    return result.images[0]


# ─────────────────────────────────────────────────────────────────────────────


def _load_lora(pipe: StableDiffusionImg2ImgPipeline, models_dir: Path, filename: str, adapter_name: str) -> None:
    """取代 pipe.load_lora_weights：先修正 text encoder 的 key 前綴，否則 text encoder 的 LoRA 會載入失敗。"""
    state_dict, network_alphas = pipe.lora_state_dict(str(models_dir), weight_name=filename)
    state_dict = _strip_legacy_text_encoder_prefix(state_dict)
    if network_alphas:
        network_alphas = _strip_legacy_text_encoder_prefix(network_alphas)
    pipe.load_lora_into_unet(
        state_dict, network_alphas=network_alphas, unet=pipe.unet, adapter_name=adapter_name, _pipeline=pipe
    )
    pipe.load_lora_into_text_encoder(
        state_dict,
        network_alphas=network_alphas,
        text_encoder=pipe.text_encoder,
        lora_scale=pipe.lora_scale,
        adapter_name=adapter_name,
        _pipeline=pipe,
    )


def _strip_legacy_text_encoder_prefix[T](entries: dict[str, T]) -> dict[str, T]:
    return {
        _TEXT_ENCODER_PREFIX + key.removeprefix(_LEGACY_TEXT_ENCODER_PREFIX)
        if key.startswith(_LEGACY_TEXT_ENCODER_PREFIX)
        else key: value
        for key, value in entries.items()
    }


def _apply_clip_skip(pipe: StableDiffusionImg2ImgPipeline, clip_skip: int | None) -> None:
    """截短 text encoder 實作 clip_skip，採 Civitai／A1111 慣例（1 = 不跳過，2 = 用倒數第二層）。

    不用 diffusers 的 clip_skip 參數：其數值比 Civitai 慣例少 1，且在 transformers 5 會因
    CLIPTextModel 已無 text_model 屬性而失敗。截短後 forward 仍會套用 final_layer_norm，結果等價。
    """
    encoder = pipe.text_encoder.encoder
    # 存成 list 而非 Module，避免被註冊成子模組
    full_layers: list[torch.nn.Module] = encoder.__dict__.setdefault(_FULL_LAYERS_KEY, list(encoder.layers))
    skipped = (clip_skip or 1) - 1
    encoder.layers = torch.nn.ModuleList(full_layers[: len(full_layers) - skipped])


def _fit_size(image: Image.Image, long_side: int) -> Image.Image:
    """等比縮放到長邊為 long_side，寬高再向下取到 8 的倍數。"""
    scale = long_side / max(image.size)
    width = max(_LATENT_MULTIPLE, int(image.width * scale) // _LATENT_MULTIPLE * _LATENT_MULTIPLE)
    height = max(_LATENT_MULTIPLE, int(image.height * scale) // _LATENT_MULTIPLE * _LATENT_MULTIPLE)
    return image.resize((width, height), Image.Resampling.LANCZOS)
