import logging

from workers.image_toon.contract import JobMessageV1, ResultMessageV1

logger = logging.getLogger(__name__)


def process_job(job: JobMessageV1) -> ResultMessageV1:
    """骨架階段：不讀檔也不跑模型，只記錄 job 並回報成功，用來驗證整條 Stream 流程。"""
    logger.info("收到 job：job_id=%s style=%s", job.job_id, job.style)
    return ResultMessageV1(job_id=job.job_id, status="succeeded")
