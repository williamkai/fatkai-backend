import sys

from loguru import logger

from app.core.config import settings


def setup_logging():
    logger.remove()

    log_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )

    is_dev = settings.MODE == "development"

    # 設定輸出至終端機
    logger.add(
        sys.stdout,
        format=log_format,
        level="DEBUG" if is_dev else "INFO",
        colorize=True,
        backtrace=is_dev,
        diagnose=is_dev,
    )
