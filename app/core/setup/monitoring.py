# app/core/setup/monitoring.py
import sys

import sentry_sdk
from loguru import logger

from app.core.config import settings


def init_monitoring() -> None:
    """
    初始化系統監控與日誌設定
    """
    # --- 1. Loguru 日誌初始化 ---
    logger.remove()  # 清除預設 handler

    log_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )

    is_dev = settings.MODE == "development"

    logger.add(
        sys.stdout,
        format=log_format,
        level="DEBUG" if is_dev else "INFO",
        colorize=True,
        backtrace=is_dev,
        diagnose=is_dev,
    )

    # --- 2. Sentry 初始化 ---
    if settings.sentry.dsn and settings.MODE != "testing":
        logger.info("📡 Initializing Sentry monitoring...")
        sentry_sdk.init(
            dsn=settings.sentry.dsn,
            environment=settings.MODE,
            traces_sample_rate=1.0 if is_dev else 0.1,
        )
