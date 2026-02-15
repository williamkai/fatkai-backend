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

    logger.add(
        sys.stdout, format=log_format, level="DEBUG" if settings.MODE == "development" else "INFO", colorize=True
    )

    if settings.MODE != "testing":
        logger.add(
            "logs/app_{time:YYYY-MM-DD}.log", rotation="00:00", retention="7 days", level="INFO", encoding="utf-8"
        )
