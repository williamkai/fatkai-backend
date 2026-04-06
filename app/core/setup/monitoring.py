import logging
import sys

import sentry_sdk
from loguru import logger
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.loguru import LoguruIntegration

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
    if settings.SENTRY.dsn and settings.MODE != "testing":
        logger.info("📡 Initializing Sentry monitoring...")

        sample_rate = 1.0 if is_dev else 0.1

        sentry_sdk.init(
            dsn=settings.SENTRY.dsn,
            environment=settings.MODE,
            integrations=[
                FastApiIntegration(),
                LoguruIntegration(
                    level=logging.INFO,  # INFO (含)以上會成為附加在錯誤中的 Breadcrumbs 軌跡
                    event_level=logging.ERROR,  # ERROR (含)以上才會成為獨立的 Issue 警報（扣除額度）
                ),
            ],
            send_default_pii=False,
            enable_logs=True,
            traces_sample_rate=sample_rate,
            profile_session_sample_rate=sample_rate,
            profile_lifecycle="trace",
        )
