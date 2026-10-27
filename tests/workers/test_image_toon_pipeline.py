# tests/workers/test_image_toon_pipeline.py
"""image_toon pipeline 單元測試：原圖像素上限。不載入 torch，renderer 以 mock 取代。"""

import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from workers.image_toon.contract import JobMessageV2
from workers.image_toon.pipeline import process_job

Image = pytest.importorskip("PIL.Image")  # 需要真實 Pillow（image-toon 依賴群組）
if not hasattr(Image, "new"):  # tests/workers/conftest.py 的 stub 沒有影像功能
    pytest.skip("需要真實 Pillow（uv run --group image-toon）", allow_module_level=True)

_PARAMS = {
    "base_model": "toon.safetensors",
    "prompt": "anime style food",
    "strength": 0.35,
    "steps": 20,
    "guidance_scale": 8.0,
    "seed": 1,
}


def _job(source_filename: str) -> JobMessageV2:
    return JobMessageV2.model_validate(
        {"version": 2, "job_id": 7, "source_filename": source_filename, "params": _PARAMS}
    )


def _write_source(uploads: Path, size: tuple[int, int]) -> str:
    filename = f"{uuid.uuid4().hex}.png"
    Image.new("RGB", size).save(uploads / filename)
    return filename


def _renderer(output: object) -> MagicMock:
    renderer = MagicMock()  # ToonRenderer 匯入 diffusers／torch，預設環境沒有，故無法 spec
    renderer.missing_model_files.return_value = []
    renderer.render.return_value = output
    return renderer


@pytest.mark.unit
def test_process_job_given_source_over_pixel_limit_will_fail_before_decoding(tmp_path: Path) -> None:
    """像素數超過上限時在解碼前就回報失敗，不進入 renderer，避免拖垮唯一的 Worker。"""
    filename = _write_source(tmp_path, (200, 100))  # 20,000 px
    renderer = _renderer(Image.new("RGB", (8, 8)))

    result = process_job(_job(filename), tmp_path, renderer, max_source_pixels=10_000)

    assert result.status == "failed"
    assert result.error is not None
    assert "像素" in result.error
    renderer.render.assert_not_called()
    assert not [p for p in tmp_path.iterdir() if p.suffix == ".webp"]


@pytest.mark.unit
def test_process_job_given_source_within_pixel_limit_will_succeed(tmp_path: Path) -> None:
    filename = _write_source(tmp_path, (100, 100))  # 10,000 px，等於上限也允許
    renderer = _renderer(Image.new("RGB", (8, 8)))

    result = process_job(_job(filename), tmp_path, renderer, max_source_pixels=10_000)

    assert result.status == "succeeded"
    assert result.output_filename is not None
    assert (tmp_path / result.output_filename).is_file()
