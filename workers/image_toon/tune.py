"""調參數工具：用 presets.toml 的某個風格轉換測試圖片，可一次掃描多組參數並輸出比較圖。

用法（建議透過 make tune-image-toon）：
    python -m workers.image_toon.tune --style cartoon --image food1.jpg food2.jpg \\
        --sweep strength=0.5,0.6,0.7 --sweep guidance_scale=6,8

輸出到 --out 目錄：每組參數一張圖、每張原圖一張比較圖（*_grid.png）、results.csv 記錄耗時。
"""

import argparse
import csv
import itertools
import resource
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import ValidationError

from workers.image_toon.engine import configure_pipeline, load_pipeline, transform_image
from workers.image_toon.presets import DEFAULT_PRESETS_PATH, StylePreset, load_presets

# 只開放不需重新載入模型或 LoRA 的參數掃描
_SWEEPABLE_KEYS = frozenset({"strength", "steps", "guidance_scale", "size", "seed", "clip_skip"})
_GRID_CELL = 384
_GRID_LABEL_HEIGHT = 28
_GRID_MAX_COLUMNS = 4

type Overrides = dict[str, Any]


def main() -> None:
    args = _parse_args()
    presets = load_presets(args.presets)
    if args.style not in presets:
        raise SystemExit(f"找不到風格 {args.style!r}，可用：{', '.join(presets)}")
    base = presets[args.style]
    variants = _build_variants(base, args.sweep)
    args.out.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    pipe = load_pipeline(args.models_dir / base.base_model, args.threads)
    configure_pipeline(pipe, base, args.models_dir)
    print(f"模型載入完成：{time.perf_counter() - started:.1f}s，峰值記憶體 {_peak_rss_mb():.0f} MB")

    rows: list[dict[str, Any]] = []
    total = len(args.image) * len(variants)
    for image_path in args.image:
        source = Image.open(image_path)
        outputs: list[tuple[str, Image.Image]] = []
        for overrides, preset in variants:
            label = _label(overrides)
            print(f"[{len(rows) + 1}/{total}] {image_path.name} {label} ...", flush=True)
            elapsed, result = _timed_transform(pipe, preset, source)
            result.save(args.out / f"{image_path.stem}__{label}.png")
            outputs.append((f"{label} ({elapsed:.0f}s)", result))
            rows.append({"image": image_path.name, "label": label, "seconds": round(elapsed, 1), **overrides})
            print(f"    完成：{elapsed:.1f}s，峰值記憶體 {_peak_rss_mb():.0f} MB", flush=True)
        _save_grid(source, outputs, args.out / f"{image_path.stem}_grid.png")

    _write_csv(rows, args.out / "results.csv")
    print(f"全部完成，結果在 {args.out}；整體峰值記憶體 {_peak_rss_mb():.0f} MB")


# ─────────────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="image_toon 調參數工具")
    parser.add_argument("--style", required=True, help="presets.toml 裡的風格名稱")
    parser.add_argument("--image", required=True, nargs="+", type=Path, help="測試圖片，可多張")
    parser.add_argument(
        "--sweep",
        action="append",
        default=[],
        help=f"掃描參數，格式 key=v1,v2；可重複，取所有組合。可用：{', '.join(sorted(_SWEEPABLE_KEYS))}",
    )
    parser.add_argument("--presets", type=Path, default=DEFAULT_PRESETS_PATH)
    parser.add_argument("--models-dir", type=Path, default=Path("models"))
    parser.add_argument("--out", type=Path, default=Path("tune_output"))
    parser.add_argument("--threads", type=int, default=2, help="PyTorch 執行緒數；伺服器 2 核 4 緒，建議 2")
    return parser.parse_args()


def _build_variants(base: StylePreset, sweeps: list[str]) -> list[tuple[Overrides, StylePreset]]:
    """把 --sweep 展開成所有組合，並逐一以 StylePreset 驗證數值範圍。"""
    axes: list[tuple[str, list[str]]] = []
    for sweep in sweeps:
        key, sep, values = sweep.partition("=")
        if not sep or key not in _SWEEPABLE_KEYS:
            raise SystemExit(f"--sweep 格式錯誤或不支援的參數：{sweep!r}")
        axes.append((key, [value.strip() for value in values.split(",") if value.strip()]))

    variants: list[tuple[Overrides, StylePreset]] = []
    for combo in itertools.product(*(values for _, values in axes)):
        overrides: Overrides = dict(zip((key for key, _ in axes), combo, strict=True))
        try:
            preset = StylePreset.model_validate({**base.model_dump(), **overrides})
        except ValidationError as error:
            raise SystemExit(f"參數不合法 {overrides}：\n{error}") from error
        variants.append(({key: getattr(preset, key) for key in overrides}, preset))
    return variants


def _timed_transform(pipe: Any, preset: StylePreset, source: Image.Image) -> tuple[float, Image.Image]:
    started = time.perf_counter()
    result = transform_image(pipe, preset, source)
    return time.perf_counter() - started, result


def _label(overrides: Overrides) -> str:
    return "_".join(f"{key}-{value}" for key, value in overrides.items()) or "preset"


def _peak_rss_mb() -> float:
    # Linux 的 ru_maxrss 單位為 KB
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _save_grid(source: Image.Image, outputs: list[tuple[str, Image.Image]], path: Path) -> None:
    """原圖放第一格，其餘依參數排列，每格下方標註參數與耗時。"""
    cells = [("original", ImageOps.exif_transpose(source).convert("RGB")), *outputs]
    columns = min(_GRID_MAX_COLUMNS, len(cells))
    rows = -(-len(cells) // columns)
    cell_height = _GRID_CELL + _GRID_LABEL_HEIGHT
    grid = Image.new("RGB", (columns * _GRID_CELL, rows * cell_height), "white")
    draw = ImageDraw.Draw(grid)
    font = ImageFont.load_default(size=14)
    for index, (label, image) in enumerate(cells):
        x, y = index % columns * _GRID_CELL, index // columns * cell_height
        thumb = ImageOps.contain(image, (_GRID_CELL, _GRID_CELL))
        grid.paste(thumb, (x + (_GRID_CELL - thumb.width) // 2, y + (_GRID_CELL - thumb.height) // 2))
        draw.text((x + 6, y + _GRID_CELL + 6), label, fill="black", font=font)
    grid.save(path)


def _write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    fieldnames = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
