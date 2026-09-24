import logging
import os
import re
import shutil
import uuid
from pathlib import Path

from workers.image_toon.contract import JobMessageV1, ResultMessageV1

logger = logging.getLogger(__name__)

# 與 API 上傳檔名規則一致：uuid4 hex + 副檔名，只允許單一檔名，杜絕路徑穿越
_SOURCE_FILENAME_PATTERN = re.compile(r"[0-9a-f]{32}\.(?:jpg|png|gif|webp)")
# API 只接受這些副檔名的結果圖
_OUTPUT_SUFFIXES = frozenset({".jpg", ".png", ".webp"})


class JobFailedError(Exception):
    """可預期的處理失敗；訊息會回報給 API 並顯示給使用者。"""


def process_job(job: JobMessageV1, uploads_dir: Path) -> ResultMessageV1:
    """處理單筆 job，可預期的失敗轉成 failed 結果；未預期例外往外拋，讓容器重啟後重試。"""
    try:
        output_filename = _transform(job, uploads_dir)
    except JobFailedError as error:
        logger.warning("job 處理失敗：job_id=%s reason=%s", job.job_id, error)
        return ResultMessageV1(job_id=job.job_id, status="failed", error=str(error))
    logger.info("job 處理完成：job_id=%s output=%s", job.job_id, output_filename)
    return ResultMessageV1(job_id=job.job_id, status="succeeded", output_filename=output_filename)


def _transform(job: JobMessageV1, uploads_dir: Path) -> str:
    """骨架階段：直接複製原圖當作結果（pass-through），用來驗證整條流程；之後替換成真正的轉換引擎。"""
    if not _SOURCE_FILENAME_PATTERN.fullmatch(job.source_filename):
        raise JobFailedError("原圖檔名格式不正確")
    source_path = uploads_dir / job.source_filename
    if not source_path.is_file():
        raise JobFailedError("找不到原圖檔案")
    if source_path.suffix not in _OUTPUT_SUFFIXES:
        raise JobFailedError("目前不支援此圖片格式的轉換")

    output_filename = f"{uuid.uuid4().hex}{source_path.suffix}"
    _atomic_copy(source_path, uploads_dir / output_filename)
    return output_filename


def _atomic_copy(source_path: Path, output_path: Path) -> None:
    """先寫隱藏暫存檔再 rename，確保 API 永遠讀不到寫到一半的檔案。"""
    temp_path = output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        shutil.copyfile(source_path, temp_path)
        os.replace(temp_path, output_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
