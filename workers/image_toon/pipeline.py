import logging
import os
import re
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

from workers.image_toon.contract import JobMessageV2, ResultMessageV1

# 只在型別檢查時引入，讓本模組不必載入 torch
if TYPE_CHECKING:
    from workers.image_toon.renderer import ToonRenderer

logger = logging.getLogger(__name__)

# 與 API 上傳檔名規則一致：uuid4 hex + 副檔名，只允許單一檔名，杜絕路徑穿越
_SOURCE_FILENAME_PATTERN = re.compile(r"[0-9a-f]{32}\.(?:jpg|png|gif|webp)")
# 結果圖一律輸出 WebP；API 依檔頭與副檔名重新驗證
_OUTPUT_SUFFIX = ".webp"
_OUTPUT_FORMAT = "WEBP"
_OUTPUT_QUALITY = 90


class JobFailedError(Exception):
    """可預期的處理失敗；訊息會回報給 API 並顯示給使用者。"""


def process_job(
    job: JobMessageV2, uploads_dir: Path, renderer: ToonRenderer, max_source_pixels: int
) -> ResultMessageV1:
    """處理單筆 job；輸入錯誤與模型執行失敗都轉成 failed 結果回報，讓試跑的管理員看得到原因。"""
    try:
        output_filename = _transform(job, uploads_dir, renderer, max_source_pixels)
    except JobFailedError as error:
        logger.warning("job 處理失敗：job_id=%s reason=%s", job.job_id, error)
        return ResultMessageV1(job_id=job.job_id, status="failed", error=str(error))
    logger.info("job 處理完成：job_id=%s output=%s", job.job_id, output_filename)
    return ResultMessageV1(job_id=job.job_id, status="succeeded", output_filename=output_filename)


def _transform(job: JobMessageV2, uploads_dir: Path, renderer: ToonRenderer, max_source_pixels: int) -> str:
    """驗證原圖與模型檔後以模型轉換，結果圖寫回 uploads 並回傳檔名。"""
    if not _SOURCE_FILENAME_PATTERN.fullmatch(job.source_filename):
        raise JobFailedError("原圖檔名格式不正確")
    source_path = uploads_dir / job.source_filename
    if not source_path.is_file():
        raise JobFailedError("找不到原圖檔案")
    missing = renderer.missing_model_files(job.params)
    if missing:
        raise JobFailedError(f"伺服器上找不到模型檔：{', '.join(missing)}")

    source = _open_source(source_path, max_source_pixels)
    try:
        result = renderer.render(job.params, source)
    except Exception as error:
        # 例如 LoRA 與主模型不相容；記錄完整 traceback，對外只回報例外類型
        logger.exception("模型執行失敗：job_id=%s", job.job_id)
        raise JobFailedError(f"模型執行失敗（{type(error).__name__}）") from error
    output_filename = f"{uuid.uuid4().hex}{_OUTPUT_SUFFIX}"
    try:
        _atomic_save(result, uploads_dir / output_filename)
    except OSError as error:
        # 常見原因是 uploads 目錄權限與 API 容器不一致；回報失敗而不是讓 worker 崩潰
        logger.exception("結果圖寫入失敗：job_id=%s", job.job_id)
        raise JobFailedError("結果圖寫入失敗") from error
    return output_filename


def _open_source(source_path: Path, max_source_pixels: int) -> Image.Image:
    """讀入整張原圖後關閉檔案；copy 保留 EXIF，由引擎依拍攝方向轉正。

    先只讀檔頭檢查像素數，超過上限就不解碼（M-016）；解碼一張超大圖可能吃掉數 GB 記憶體。"""
    try:
        with Image.open(source_path) as image:
            pixels = image.width * image.height
            if pixels > max_source_pixels:
                raise JobFailedError(
                    f"原圖像素過大（{pixels / 1_000_000:.1f} MP，上限 {max_source_pixels / 1_000_000:.1f} MP）"
                )
            image.load()
            return image.copy()
    except (OSError, Image.DecompressionBombError) as error:
        raise JobFailedError("原圖無法讀取") from error


def _atomic_save(image: Image.Image, output_path: Path) -> None:
    """先寫隱藏暫存檔再 rename，確保 API 永遠讀不到寫到一半的檔案。"""
    temp_path = output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        image.save(temp_path, format=_OUTPUT_FORMAT, quality=_OUTPUT_QUALITY)
        os.replace(temp_path, output_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
