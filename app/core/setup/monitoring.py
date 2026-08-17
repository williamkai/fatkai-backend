import logging
import sys

import sentry_sdk
from loguru import logger
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.loguru import LoguruIntegration
from sentry_sdk.types import Event, Hint, Log
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.setup.sql_debug import register_sql_debug_listeners
from app.database.postgres import engine

_NOISY_THIRD_PARTY_LOGGERS = ("httpx", "httpcore", "authlib", "urllib3", "redis")
_DB_REDACTED_MESSAGE = "Database operation failed (details hidden)"
_DB_DETAIL_MARKERS = ("[sql:", "[parameters:", "sqlalchemy.exc.", "db flush error", "bootstrap failed")


def init_monitoring() -> None:
    """
    初始化系統監控與全域日誌設定（門面模式 / 總調度台）
    """
    is_dev = settings.MODE == "development"

    # 1. 初始化日誌核心
    _init_loguru(is_dev)

    # 2. 強制攔截第三方套件日誌
    _intercept_standard_logging()
    _silence_noisy_loggers()

    # 2.1 本地 SQL 除錯（DEBUG_SQL=true 且 development）
    if is_dev and settings.DEBUG_SQL:
        _init_sqlalchemy_engine_logging()
        register_sql_debug_listeners(engine)
        logger.info("🔍 DEBUG_SQL enabled: SQLAlchemy engine logging")

    # 3. 生產環境下啟用 Sentry
    if settings.SENTRY.dsn and settings.MODE == "production":
        _init_sentry(settings.MODE)


class InterceptHandler(logging.Handler):
    """
    將標準庫 logging 的日誌強制轉發至 Loguru 的自訂處理器
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame, depth = sys._getframe(6), 6
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())


def _init_loguru(is_dev: bool) -> None:
    """配置 Loguru 的輸出格式與除錯參數"""
    logger.remove()  # 清除預設 handler

    log_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )

    logger.add(
        sys.stdout,
        format=log_format,
        level="DEBUG" if is_dev else "INFO",
        colorize=True,
        backtrace=is_dev,
        diagnose=is_dev,
    )


def _init_sqlalchemy_engine_logging() -> None:
    """將 sqlalchemy.engine INFO 導入 Loguru，輸出每條 SQL 內容。"""
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)


def _intercept_standard_logging() -> None:
    """接管並重導向 Python 標準庫與 Uvicorn 的日誌"""
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)

    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        mod_logger = logging.getLogger(logger_name)
        mod_logger.handlers = [InterceptHandler()]
        mod_logger.propagate = False


def _silence_noisy_loggers() -> None:
    """壓制第三方 HTTP 套件 DEBUG trace，避免 dev 日誌被外部請求細節淹沒。"""
    for name in _NOISY_THIRD_PARTY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _before_send(event: Event, hint: Hint) -> Event:
    """DB事件只保留安全stack metadata，移除parameters、request與locals。"""
    if not _hint_has_sqlalchemy_error(hint) and not _contains_db_detail(event):
        return event
    event["message"] = _DB_REDACTED_MESSAGE
    event["logentry"] = {"message": _DB_REDACTED_MESSAGE}
    for key in ("request", "breadcrumbs", "extra", "contexts", "user", "threads", "tags"):
        event.pop(key, None)
    exception = event.get("exception")
    if isinstance(exception, dict):
        values = exception.get("values")
        if isinstance(values, list):
            for value in values:
                _redact_exception_value(value)
    return event


def _before_send_log(log: Log, _hint: Hint) -> Log:
    """阻止SQLAlchemy detail經Sentry Logs body／attributes外送。"""
    if not _contains_db_detail(log):
        return log
    log["body"] = _DB_REDACTED_MESSAGE
    attributes = log.get("attributes", {})
    log["attributes"] = {
        key: value
        for key, value in attributes.items()
        if key == "sentry.origin" or key.startswith("code.") or key == "logger.name"
    }
    return log


def _hint_has_sqlalchemy_error(hint: Hint) -> bool:
    exc_info = hint.get("exc_info")
    if not isinstance(exc_info, tuple) or len(exc_info) < 2:
        return False
    error = exc_info[1]
    if not isinstance(error, BaseException):
        return False
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        if isinstance(error, SQLAlchemyError):
            return True
        seen.add(id(error))
        error = error.__cause__ or error.__context__
    return False


def _contains_db_detail(value: object) -> bool:
    if isinstance(value, str):
        lowered = value.lower()
        return any(marker in lowered for marker in _DB_DETAIL_MARKERS)
    if isinstance(value, dict):
        return any(_contains_db_detail(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_db_detail(item) for item in value)
    return False


def _redact_exception_value(value: object) -> None:
    if not isinstance(value, dict):
        return
    value["value"] = _DB_REDACTED_MESSAGE
    for key in tuple(value):
        if key not in {"type", "module", "value", "stacktrace"}:
            value.pop(key, None)
    stacktrace = value.get("stacktrace")
    if not isinstance(stacktrace, dict):
        return
    frames = stacktrace.get("frames")
    if isinstance(frames, list):
        for frame in frames:
            if isinstance(frame, dict):
                frame.pop("vars", None)


def _init_sentry(environment: str) -> None:
    """初始化 Sentry APM 效能監控"""
    logger.info("📡 Initializing Sentry monitoring for Production...")
    sample_rate = 0.1

    sentry_sdk.init(
        dsn=settings.SENTRY.dsn,
        environment=environment,
        integrations=[
            FastApiIntegration(),
            LoguruIntegration(
                level=logging.INFO,
                event_level=logging.ERROR,
            ),
        ],
        send_default_pii=False,
        before_send=_before_send,
        before_send_log=_before_send_log,
        include_local_variables=False,
        max_request_body_size="never",
        enable_logs=True,
        traces_sample_rate=sample_rate,
        profile_session_sample_rate=sample_rate,
        profile_lifecycle="trace",
    )
