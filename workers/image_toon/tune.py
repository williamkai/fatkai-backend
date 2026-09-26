"""調參數工具：用 TOML 參數檔中的一組或多組參數轉換測試圖片，可一次掃描多組參數並輸出比較圖。

正式風格由管理後台管理（見 docs/adr/0009-image-transform-styles-in-database.md）；本工具用於開發機大量比較。
參數檔格式：每個 [section] 是一組 GenerationParams，例如 models/presets_lab.toml。

用法（建議透過 make tune-image-toon）：
    python -m workers.image_toon.tune --presets models/presets_lab.toml --style cartoon illustration \\
        --image food1.jpg food2.jpg --sweep strength=0.5,0.6,0.7 --sweep guidance_scale=6,8

輸出到 --out 目錄：每組參數一張圖、每張原圖一張比較圖（*_grid.png，每列一個風格）、results.csv 記錄耗時。
"""

import argparse
import csv
import gc
import itertools
import resource
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import ValidationError

from workers.image_toon.engine import configure_pipeline, load_pipeline, transform_image
from workers.image_toon.presets import GenerationParams, load_presets

# 只開放不需重新載入模型或 LoRA 的參數掃描
_SWEEPABLE_KEYS = frozenset({"strength", "steps", "guidance_scale", "size", "seed", "clip_skip"})
_GRID_CELL = 384
_GRID_LABEL_HEIGHT = 28

type Overrides = dict[str, Any]
# (風格名稱, 風格設定, 參數組合)
type StylePlan = tuple[str, GenerationParams, list[tuple[Overrides, GenerationParams]]]


def main() -> None:
    args = _parse_args()
    presets = load_presets(args.presets)
    unknown = [style for style in args.style if style not in presets]
    if unknown:
        raise SystemExit(f"找不到風格 {', '.join(unknown)}，可用：{', '.join(presets)}")
    # 先驗證所有風格的參數組合，避免跑到一半才因參數錯誤中止
    plans: list[StylePlan] = [
        (style, presets[style], _build_variants(presets[style], args.sweep)) for style in args.style
    ]
    args.out.mkdir(parents=True, exist_ok=True)

    total = len(args.image) * sum(len(variants) for _, _, variants in plans)
    results: list[_Result] = []
    for plan in plans:
        results.extend(_run_style(args, plan, len(results), total))
        # 換下一個主模型前釋放目前的 pipeline，避免兩個模型同時佔用記憶體
        gc.collect()

    for image_path in args.image:
        grid_rows = [
            [result.cell for result in results if result.image_path == image_path and result.style == style]
            for style, _, _ in plans
        ]
        _save_grid(Image.open(image_path), grid_rows, args.out / f"{image_path.stem}_grid.png")
    _write_csv([r.row for r in results], args.out / "results.csv")
    print(f"全部完成，結果在 {args.out}；整體峰值記憶體 {_peak_rss_mb():.0f} MB")


# ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Result:
    image_path: Path
    style: str
    label: str
    seconds: float
    image: Image.Image
    overrides: Overrides

    @property
    def cell(self) -> tuple[str, Image.Image]:
        return f"{self.style} {self.label} ({self.seconds:.0f}s)", self.image

    @property
    def row(self) -> dict[str, Any]:
        base = {"style": self.style, "image": self.image_path.name, "label": self.label, "seconds": self.seconds}
        return {**base, **self.overrides}


def _run_style(args: argparse.Namespace, plan: StylePlan, done: int, total: int) -> list[_Result]:
    """載入單一風格的主模型，對每張圖片跑完所有參數組合；回傳後 pipeline 即可被回收。"""
    style, preset, variants = plan
    started = time.perf_counter()
    pipe = load_pipeline(args.models_dir / preset.base_model, args.threads)
    print(f"[{style}] 模型載入完成：{time.perf_counter() - started:.1f}s，峰值記憶體 {_peak_rss_mb():.0f} MB")

    results: list[_Result] = []
    for image_path in args.image:
        source = Image.open(image_path)
        for overrides, variant in variants:
            label = _label(overrides)
            print(f"[{done + len(results) + 1}/{total}] {style} {image_path.name} {label} ...", flush=True)
            # clip_skip 在 configure 階段套用，每組參數都要重新設定
            configure_pipeline(pipe, variant, args.models_dir)
            elapsed, image = _timed_transform(pipe, variant, source)
            image.save(args.out / f"{image_path.stem}__{style}__{label}.png")
            results.append(_Result(image_path, style, label, round(elapsed, 1), image, overrides))
            print(f"    完成：{elapsed:.1f}s，峰值記憶體 {_peak_rss_mb():.0f} MB", flush=True)
    return results


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="image_toon 調參數工具")
    parser.add_argument("--style", required=True, nargs="+", help="參數檔裡的 section 名稱，可多個以比較不同模型")
    parser.add_argument("--image", required=True, nargs="+", type=Path, help="測試圖片，可多張")
    parser.add_argument(
        "--sweep",
        action="append",
        default=[],
        help=f"掃描參數，格式 key=v1,v2；可重複，取所有組合。可用：{', '.join(sorted(_SWEEPABLE_KEYS))}",
    )
    parser.add_argument("--presets", type=Path, required=True, help="TOML 參數檔，每個 [section] 是一組參數")
    parser.add_argument("--models-dir", type=Path, default=Path("models"))
    parser.add_argument("--out", type=Path, default=Path("tune_output"))
    parser.add_argument("--threads", type=int, default=2, help="PyTorch 執行緒數；伺服器 2 核 4 緒，建議 2")
    return parser.parse_args()


def _build_variants(base: GenerationParams, sweeps: list[str]) -> list[tuple[Overrides, GenerationParams]]:
    """把 --sweep 展開成所有組合，並逐一以 GenerationParams 驗證數值範圍。"""
    axes: list[tuple[str, list[str]]] = []
    for sweep in sweeps:
        key, sep, values = sweep.partition("=")
        if not sep or key not in _SWEEPABLE_KEYS:
            raise SystemExit(f"--sweep 格式錯誤或不支援的參數：{sweep!r}")
        axes.append((key, [value.strip() for value in values.split(",") if value.strip()]))

    variants: list[tuple[Overrides, GenerationParams]] = []
    for combo in itertools.product(*(values for _, values in axes)):
        overrides: Overrides = dict(zip((key for key, _ in axes), combo, strict=True))
        try:
            preset = GenerationParams.model_validate({**base.model_dump(), **overrides})
        except ValidationError as error:
            raise SystemExit(f"參數不合法 {overrides}：\n{error}") from error
        variants.append(({key: getattr(preset, key) for key in overrides}, preset))
    return variants


def _timed_transform(pipe: Any, preset: GenerationParams, source: Image.Image) -> tuple[float, Image.Image]:
    started = time.perf_counter()
    result = transform_image(pipe, preset, source)
    return time.perf_counter() - started, result


def _label(overrides: Overrides) -> str:
    return "_".join(f"{key}-{value}" for key, value in overrides.items()) or "preset"


def _peak_rss_mb() -> float:
    # Linux 的 ru_maxrss 單位為 KB
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _save_grid(source: Image.Image, grid_rows: list[list[tuple[str, Image.Image]]], path: Path) -> None:
    """每列一個風格：第一格放原圖，其餘依參數排列，每格下方標註風格、參數與耗時。"""
    original = ("original", ImageOps.exif_transpose(source).convert("RGB"))
    cells_by_row = [[original, *row] for row in grid_rows]
    columns = max(len(row) for row in cells_by_row)
    cell_height = _GRID_CELL + _GRID_LABEL_HEIGHT
    grid = Image.new("RGB", (columns * _GRID_CELL, len(cells_by_row) * cell_height), "white")
    draw = ImageDraw.Draw(grid)
    font = ImageFont.load_default(size=14)
    for row_index, cells in enumerate(cells_by_row):
        for column_index, (label, image) in enumerate(cells):
            x, y = column_index * _GRID_CELL, row_index * cell_height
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
